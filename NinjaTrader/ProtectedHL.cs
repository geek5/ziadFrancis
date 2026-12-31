// ProtectedHL.cs — NinjaTrader 8 indicator
// Port of the "Protected Highs & Lows" logic (ProtectedHL_Fib50/protected_hl.py, itself a port of the Pine script).
//
// State machine (evaluated on bar close):
//  - swings by pivots (LeftBars / RightBars), like ta.pivothigh / ta.pivotlow;
//  - trend 0 -> +1 on a close above the last swing high (protected LOW is set),
//    trend 0 -> -1 on a close below the last swing low (protected HIGH is set);
//  - flip on a close through the protected level (protected high/low BROKEN -> new opposite level);
//  - ratchet: on a close beyond a new reference swing, the protected level moves up/down.
//  - The swing bar itself only counts if the 1-minute data shows its extreme formed after the opposite extreme.
//
// Voice alerts: Windows speech (SAPI, no extra reference needed) + optional NinjaTrader Alert()/sound file.
#region Using declarations
using System;
using System.Collections.Generic;
using System.ComponentModel;
using System.ComponentModel.DataAnnotations;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Threading;
using System.Windows;
using System.Windows.Media;
using System.Xml.Serialization;
using NinjaTrader.Cbi;
using NinjaTrader.Gui;
using NinjaTrader.Gui.Chart;
using NinjaTrader.Gui.Tools;
using NinjaTrader.Data;
using NinjaTrader.NinjaScript;
using NinjaTrader.NinjaScript.DrawingTools;
#endregion

namespace NinjaTrader.NinjaScript.Indicators
{
	public class ProtectedHL : Indicator
	{
		// ---- internal state ----
		private int trend;
		private double protHi, protLo;
		private int protHiBar, protLoBar;
		private double lastHi, lastLo;
		private int lastHiBar, lastLoBar;
		private double refPx;
		private int refBar;
		private int updBar;               // -1 == na
		private int eventCount;
		private string hiTag, loTag;      // tags of the active (extending) lines
		private bool useM1;
		private List<bool> hiAfterLo, loAfterHi;
		private Series<double> trendSeries;
		private static readonly object speechLock = new object();

		protected override void OnStateChange()
		{
			if (State == State.SetDefaults)
			{
				Description = "Protected Highs & Lows (port du script Pine / protected_hl.py) avec alertes vocales.";
				Name = "ProtectedHL";
				Calculate = Calculate.OnBarClose;
				IsOverlay = true;
				DisplayInDataBox = true;
				DrawOnPricePanel = true;
				PaintPriceMarkers = false;
				IsSuspendedWhileInactive = false;
				MaximumBarsLookBack = MaximumBarsLookBack.Infinite;

				LeftBars = 5;
				RightBars = 5;
				Lookback = 1500;
				UseM1Intrabar = true;

				ProtectedHighBrush = Brushes.Crimson;
				ProtectedLowBrush = Brushes.LimeGreen;
				LineWidth = 2;
				ShowLabels = true;

				AlertsEnabled = true;
				VoiceEnabled = true;
				AlertOnNew = true;
				AlertOnBreak = true;
				AlertOnRatchet = true;
				SpeakPrice = true;
				VoiceRate = 0;
				VoiceVolume = 100;
				UseSoundFile = false;
				SoundFile = "Alert2.wav";
				ShowInAlertsWindow = true;
				TestVoice = true;

				TextNewLow = "{0} : nouveau protected low à {1}";
				TextNewHigh = "{0} : nouveau protected high à {1}";
				TextBreakHigh = "{0} : protected high cassé, tendance haussière. Protected low à {1}";
				TextBreakLow = "{0} : protected low cassé, tendance baissière. Protected high à {1}";
				TextRatchetLow = "{0} : protected low remonté à {1}";
				TextRatchetHigh = "{0} : protected high abaissé à {1}";

				// Plots are transparent (values available in Data Box / strategies); lines are drawn with Draw.Line.
				AddPlot(new Stroke(Brushes.Transparent, 1), PlotStyle.Hash, "ProtectedHigh");
				AddPlot(new Stroke(Brushes.Transparent, 1), PlotStyle.Hash, "ProtectedLow");
			}
			else if (State == State.Configure)
			{
				bool primaryIsM1 = BarsPeriod.BarsPeriodType == BarsPeriodType.Minute && BarsPeriod.Value == 1;
				useM1 = UseM1Intrabar && !primaryIsM1;
				if (useM1)
					AddDataSeries(BarsPeriodType.Minute, 1);
			}
			else if (State == State.Realtime)
			{
				// Test at startup: confirms voice / sound work without waiting for a real signal.
				if (AlertsEnabled && TestVoice)
				{
					string tmsg = "ProtectedHL : test des alertes vocales";
					if (VoiceEnabled) Speak(tmsg);
					if (UseSoundFile && !string.IsNullOrEmpty(SoundFile))
						PlaySound(System.IO.Path.IsPathRooted(SoundFile) ? SoundFile
							: System.IO.Path.Combine(NinjaTrader.Core.Globals.InstallDir, "sounds", SoundFile));
					Print(tmsg);
				}
			}
			else if (State == State.DataLoaded)
			{
				trendSeries = new Series<double>(this, MaximumBarsLookBack.Infinite);
				hiAfterLo = new List<bool>();
				loAfterHi = new List<bool>();
				trend = 0;
				protHi = protLo = double.NaN;
				protHiBar = protLoBar = -1;
				lastHi = lastLo = double.NaN;
				lastHiBar = lastLoBar = -1;
				refPx = double.NaN; refBar = -1; updBar = -1;
				eventCount = 0;
				hiTag = loTag = null;
			}
		}

		protected override void OnBarUpdate()
		{
			if (BarsInProgress != 0)
				return;

			// ---- intrabar order flags (hi_after_lo / lo_after_hi) ----
			while (hiAfterLo.Count <= CurrentBar) { hiAfterLo.Add(false); loAfterHi.Add(false); }
			ComputeFlags(0);
			if (CurrentBar >= 1) ComputeFlags(1);   // previous bar: last M1 bar is surely processed now

			int b = CurrentBar;
			int pivBar = b - RightBars;

			// ---- pivots known at bar b (pivot at bar p = b - right) ----
			double swHi = double.NaN, swLo = double.NaN;
			if (b >= LeftBars + RightBars)
			{
				double h = High[RightBars], l = Low[RightBars];
				bool isPh = true, isPl = true;
				for (int k = RightBars + 1; k <= RightBars + LeftBars; k++)
				{
					if (!(h > High[k])) isPh = false;
					if (!(l < Low[k])) isPl = false;
				}
				for (int k = 0; k < RightBars; k++)
				{
					if (!(h >= High[k])) isPh = false;
					if (!(l <= Low[k])) isPl = false;
				}
				if (isPh) swHi = h;
				if (isPl) swLo = l;
			}

			if (!double.IsNaN(swHi)) { lastHi = swHi; lastHiBar = pivBar; }
			if (!double.IsNaN(swLo)) { lastLo = swLo; lastLoBar = pivBar; }

			double c = Close[0];

			if (trend == 0 && !double.IsNaN(lastHi) && !double.IsNaN(lastLo))
			{
				if (c > lastHi)
				{
					trend = 1;
					LowestSince(b, lastHiBar, out protLo, out protLoBar);
					OnLevel(false, protLo, protLoBar, "init");
					updBar = b;
				}
				else if (c < lastLo)
				{
					trend = -1;
					HighestSince(b, lastLoBar, out protHi, out protHiBar);
					OnLevel(true, protHi, protHiBar, "init");
					updBar = b;
				}
			}

			if (trend == -1 && !double.IsNaN(swLo) && updBar >= 0 && pivBar >= updBar)
				if (double.IsNaN(refPx) || swLo < refPx) { refPx = swLo; refBar = pivBar; }
			if (trend == 1 && !double.IsNaN(swHi) && updBar >= 0 && pivBar >= updBar)
				if (double.IsNaN(refPx) || swHi > refPx) { refPx = swHi; refBar = pivBar; }

			if (trend == -1)
			{
				if (!double.IsNaN(protHi) && c > protHi)
				{
					trend = 1;
					EndLine(true);
					LowestSince(b, protHiBar, out protLo, out protLoBar);
					protHi = double.NaN; refPx = double.NaN; updBar = b;
					OnLevel(false, protLo, protLoBar, "flip");
				}
				else if (!double.IsNaN(refPx) && c < refPx)
				{
					EndLine(true);
					HighestSince(b, refBar, out protHi, out protHiBar);
					refPx = double.NaN; updBar = b;
					OnLevel(true, protHi, protHiBar, "ratchet");
				}
			}
			else if (trend == 1)
			{
				if (!double.IsNaN(protLo) && c < protLo)
				{
					trend = -1;
					EndLine(false);
					HighestSince(b, protLoBar, out protHi, out protHiBar);
					protLo = double.NaN; refPx = double.NaN; updBar = b;
					OnLevel(true, protHi, protHiBar, "flip");
				}
				else if (!double.IsNaN(refPx) && c > refPx)
				{
					EndLine(false);
					LowestSince(b, refBar, out protLo, out protLoBar);
					refPx = double.NaN; updBar = b;
					OnLevel(false, protLo, protLoBar, "ratchet");
				}
			}

			// ---- outputs ----
			trendSeries[0] = trend;
			if (!double.IsNaN(protHi)) ProtectedHigh[0] = protHi;
			if (!double.IsNaN(protLo)) ProtectedLow[0] = protLo;

			// extend active lines to the current bar
			if (hiTag != null && !double.IsNaN(protHi))
				Draw.Line(this, hiTag, false, CurrentBar - protHiBar, protHi, 0, protHi, ProtectedHighBrush, DashStyleHelper.Solid, LineWidth);
			if (loTag != null && !double.IsNaN(protLo))
				Draw.Line(this, loTag, false, CurrentBar - protLoBar, protLo, 0, protLo, ProtectedLowBrush, DashStyleHelper.Solid, LineWidth);
		}

		// ===================== helpers =====================

		private void ComputeFlags(int ago)
		{
			int bar = CurrentBar - ago;
			bool hAfterL, lAfterH;
			if (!useM1 || !TryM1Order(ago, out hAfterL, out lAfterH))
			{
				// fallback without 1-minute data: bullish candle -> low first, then high
				hAfterL = Close[ago] >= Open[ago];
				lAfterH = Close[ago] < Open[ago];
			}
			hiAfterLo[bar] = hAfterL;
			loAfterHi[bar] = lAfterH;
		}

		// Same rule as data.py: first M1 touching the low, then a strictly later M1 touching the high (and vice versa).
		private bool TryM1Order(int ago, out bool hAfterL, out bool lAfterH)
		{
			hAfterL = lAfterH = false;
			if (CurrentBars[1] < 0) return false;
			DateTime tEnd = Times[0][ago];
			DateTime tStart = CurrentBar - ago >= 1 ? Times[0][ago + 1] : DateTime.MinValue;
			double H = High[ago], L = Low[ago], eps = TickSize * 0.5;

			// collect M1 bars in (tStart, tEnd], newest first
			int firstLo = int.MaxValue, lastLo = -1, firstHi = int.MaxValue, lastHi = -1;
			var hits = new List<int[]>(); // [isHi, isLo] newest -> oldest
			for (int k = 0; k <= CurrentBars[1]; k++)
			{
				DateTime t = Times[1][k];
				if (t <= tStart) break;
				if (t > tEnd) continue;
				hits.Add(new int[] { Highs[1][k] >= H - eps ? 1 : 0, Lows[1][k] <= L + eps ? 1 : 0 });
				if (hits.Count > 100000) break;
			}
			if (hits.Count == 0) return false;
			int n = hits.Count;
			for (int i = 0; i < n; i++)
			{
				int pos = n - 1 - i; // chronological position
				if (hits[i][0] == 1) { firstHi = Math.Min(firstHi, pos); lastHi = Math.Max(lastHi, pos); }
				if (hits[i][1] == 1) { firstLo = Math.Min(firstLo, pos); lastLo = Math.Max(lastLo, pos); }
			}
			if (lastHi < 0 || lastLo < 0) return false; // M1 does not match primary bar range
			hAfterL = lastHi > firstLo;
			lAfterH = lastLo > firstHi;
			return true;
		}

		private bool InclFlag(List<bool> flags, int bar, int fromBar)
		{
			int idx = bar - Math.Max(0, Math.Min(bar - fromBar, 1999));
			return idx >= 0 && idx < flags.Count && flags[idx];
		}

		// f_highestSinceCapped / f_lowestSinceCapped : extreme over (from, bar] or [from, bar]; ties -> most recent bar
		private void ExtremeSince(int bar, int fromBar, bool wantMax, out double val, out int valBar)
		{
			bool incl = wantMax ? InclFlag(hiAfterLo, bar, fromBar) : InclFlag(loAfterHi, bar, fromBar);
			int full = bar - fromBar;
			int n = Math.Max(0, Math.Min(full, Lookback));
			int last = (!incl && n == full && n > 0) ? n - 1 : n;
			last = Math.Min(last, CurrentBar);
			val = wantMax ? High.GetValueAt(bar) : Low.GetValueAt(bar);
			valBar = bar;
			for (int k = 1; k <= last; k++)
			{
				int idx = bar - k;
				double v = wantMax ? High.GetValueAt(idx) : Low.GetValueAt(idx);
				if (wantMax ? v > val : v < val) { val = v; valBar = idx; }
			}
		}

		private void HighestSince(int bar, int fromBar, out double v, out int vb) { ExtremeSince(bar, fromBar, true, out v, out vb); }
		private void LowestSince(int bar, int fromBar, out double v, out int vb) { ExtremeSince(bar, fromBar, false, out v, out vb); }

		private void EndLine(bool isHigh)
		{
			// Extend the active line up to the bar that breaks/replaces it, then stop extending it.
			if (isHigh && hiTag != null && !double.IsNaN(protHi))
				Draw.Line(this, hiTag, false, CurrentBar - protHiBar, protHi, 0, protHi, ProtectedHighBrush, DashStyleHelper.Solid, LineWidth);
			if (!isHigh && loTag != null && !double.IsNaN(protLo))
				Draw.Line(this, loTag, false, CurrentBar - protLoBar, protLo, 0, protLo, ProtectedLowBrush, DashStyleHelper.Solid, LineWidth);
			if (isHigh) hiTag = null; else loTag = null;
		}

		private void OnLevel(bool isHigh, double price, int levelBar, string cause)
		{
			eventCount++;
			string tag = "PHL_" + (isHigh ? "H_" : "L_") + eventCount;
			Brush br = isHigh ? ProtectedHighBrush : ProtectedLowBrush;
			int startAgo = CurrentBar - levelBar;
			Draw.Line(this, tag, false, startAgo, price, 0, price, br, DashStyleHelper.Solid, LineWidth);
			if (ShowLabels)
				Draw.Text(this, tag + "_lbl", false, isHigh ? "PH" : "PL", startAgo, price,
					isHigh ? 10 : -10, br, new SimpleFont("Arial", 10), TextAlignment.Center,
					Brushes.Transparent, Brushes.Transparent, 0);
			if (isHigh) hiTag = tag; else loTag = tag;

			if (!AlertsEnabled || State != State.Realtime) return;
			string fmt;
			if (cause == "flip") { if (!AlertOnBreak) return; fmt = isHigh ? TextBreakLow : TextBreakHigh; }
			else if (cause == "ratchet") { if (!AlertOnRatchet) return; fmt = isHigh ? TextRatchetHigh : TextRatchetLow; }
			else { if (!AlertOnNew) return; fmt = isHigh ? TextNewHigh : TextNewLow; }

			string inst = Instrument != null ? Instrument.MasterInstrument.Name : "";
			string px = Instrument != null ? Instrument.MasterInstrument.FormatPrice(price) : price.ToString();
			string msg;
			try { msg = string.Format(fmt, inst, px); } catch { msg = fmt; }
			string spoken;
			try { spoken = SpeakPrice ? msg : string.Format(fmt.Replace("{1}", ""), inst, ""); } catch { spoken = msg; }

			string sound = "";
			if (UseSoundFile && !string.IsNullOrEmpty(SoundFile))
				sound = System.IO.Path.IsPathRooted(SoundFile) ? SoundFile
					: System.IO.Path.Combine(NinjaTrader.Core.Globals.InstallDir, "sounds", SoundFile);

			if (ShowInAlertsWindow)
				Alert("ProtectedHL_" + eventCount, Priority.High, msg, sound, 0,
					isHigh ? Brushes.DarkRed : Brushes.DarkGreen, Brushes.White);
			else if (sound != "")
				PlaySound(sound);

			if (VoiceEnabled)
				Speak(spoken);
		}

		// Windows text-to-speech via SAPI COM (late bound -> no extra DLL reference needed).
		private void Speak(string text)
		{
			int rate = VoiceRate, vol = VoiceVolume;
			var th = new Thread(() =>
			{
				lock (speechLock)
				{
					object voice = null;
					try
					{
						Type tp = Type.GetTypeFromProgID("SAPI.SpVoice");
						if (tp == null) return;
						voice = Activator.CreateInstance(tp);
						tp.InvokeMember("Rate", BindingFlags.SetProperty, null, voice, new object[] { rate });
						tp.InvokeMember("Volume", BindingFlags.SetProperty, null, voice, new object[] { vol });
						tp.InvokeMember("Speak", BindingFlags.InvokeMethod, null, voice, new object[] { text, 0 });
					}
					catch (Exception ex) { NinjaTrader.Code.Output.Process("ProtectedHL speech error: " + ex.Message, PrintTo.OutputTab1); }
					finally { if (voice != null) try { Marshal.ReleaseComObject(voice); } catch { } }
				}
			});
			th.SetApartmentState(ApartmentState.STA);
			th.IsBackground = true;
			th.Start();
		}

		#region Properties
		[NinjaScriptProperty]
		[Range(1, int.MaxValue)]
		[Display(Name = "Pivot gauche (left)", Order = 1, GroupName = "1. Paramètres")]
		public int LeftBars { get; set; }

		[NinjaScriptProperty]
		[Range(1, int.MaxValue)]
		[Display(Name = "Pivot droite (right)", Order = 2, GroupName = "1. Paramètres")]
		public int RightBars { get; set; }

		[NinjaScriptProperty]
		[Range(10, 100000)]
		[Display(Name = "Lookback max (barres)", Order = 3, GroupName = "1. Paramètres")]
		public int Lookback { get; set; }

		[NinjaScriptProperty]
		[Display(Name = "Ordre intrabar via M1", Description = "Charge une série 1 minute pour savoir si le plus haut s'est formé après le plus bas (comme le Pine).", Order = 4, GroupName = "1. Paramètres")]
		public bool UseM1Intrabar { get; set; }

		[XmlIgnore]
		[Display(Name = "Couleur protected high", Order = 1, GroupName = "2. Affichage")]
		public Brush ProtectedHighBrush { get; set; }
		[Browsable(false)]
		public string ProtectedHighBrushSerializable { get { return Serialize.BrushToString(ProtectedHighBrush); } set { ProtectedHighBrush = Serialize.StringToBrush(value); } }

		[XmlIgnore]
		[Display(Name = "Couleur protected low", Order = 2, GroupName = "2. Affichage")]
		public Brush ProtectedLowBrush { get; set; }
		[Browsable(false)]
		public string ProtectedLowBrushSerializable { get { return Serialize.BrushToString(ProtectedLowBrush); } set { ProtectedLowBrush = Serialize.StringToBrush(value); } }

		[Range(1, 10)]
		[Display(Name = "Épaisseur ligne", Order = 3, GroupName = "2. Affichage")]
		public int LineWidth { get; set; }

		[Display(Name = "Afficher labels PH/PL", Order = 4, GroupName = "2. Affichage")]
		public bool ShowLabels { get; set; }

		[Display(Name = "Alertes activées", Order = 1, GroupName = "3. Alertes")]
		public bool AlertsEnabled { get; set; }
		[Display(Name = "Alerte vocale (voix Windows)", Order = 2, GroupName = "3. Alertes")]
		public bool VoiceEnabled { get; set; }
		[Display(Name = "Alerte : nouveau niveau (init)", Order = 3, GroupName = "3. Alertes")]
		public bool AlertOnNew { get; set; }
		[Display(Name = "Alerte : niveau cassé (flip)", Order = 4, GroupName = "3. Alertes")]
		public bool AlertOnBreak { get; set; }
		[Display(Name = "Alerte : niveau décalé (ratchet)", Order = 5, GroupName = "3. Alertes")]
		public bool AlertOnRatchet { get; set; }
		[Display(Name = "Dire le prix", Order = 6, GroupName = "3. Alertes")]
		public bool SpeakPrice { get; set; }
		[Range(-10, 10)]
		[Display(Name = "Vitesse voix (-10..10)", Order = 7, GroupName = "3. Alertes")]
		public int VoiceRate { get; set; }
		[Range(0, 100)]
		[Display(Name = "Volume voix (0..100)", Order = 8, GroupName = "3. Alertes")]
		public int VoiceVolume { get; set; }
		[Display(Name = "Jouer un fichier son", Order = 9, GroupName = "3. Alertes")]
		public bool UseSoundFile { get; set; }
		[Display(Name = "Fichier son (.wav)", Description = "Nom dans NinjaTrader 8\\sounds (ex. Alert2.wav) ou chemin complet.", Order = 10, GroupName = "3. Alertes")]
		public string SoundFile { get; set; }
		[Display(Name = "Afficher dans fenêtre Alerts", Order = 11, GroupName = "3. Alertes")]
		public bool ShowInAlertsWindow { get; set; }

		[Display(Name = "Tester la voix au chargement", Description = "Dit une phrase de test quand l'indicateur passe en temps réel.", Order = 12, GroupName = "3. Alertes")]
		public bool TestVoice { get; set; }

		[Display(Name = "Texte nouveau protected low", Description = "{0} = instrument, {1} = prix", Order = 1, GroupName = "4. Textes")]
		public string TextNewLow { get; set; }
		[Display(Name = "Texte nouveau protected high", Order = 2, GroupName = "4. Textes")]
		public string TextNewHigh { get; set; }
		[Display(Name = "Texte protected high cassé", Order = 3, GroupName = "4. Textes")]
		public string TextBreakHigh { get; set; }
		[Display(Name = "Texte protected low cassé", Order = 4, GroupName = "4. Textes")]
		public string TextBreakLow { get; set; }
		[Display(Name = "Texte protected low remonté", Order = 5, GroupName = "4. Textes")]
		public string TextRatchetLow { get; set; }
		[Display(Name = "Texte protected high abaissé", Order = 6, GroupName = "4. Textes")]
		public string TextRatchetHigh { get; set; }

		[Browsable(false)]
		[XmlIgnore]
		public Series<double> ProtectedHigh { get { return Values[0]; } }

		[Browsable(false)]
		[XmlIgnore]
		public Series<double> ProtectedLow { get { return Values[1]; } }

		[Browsable(false)]
		[XmlIgnore]
		public Series<double> Trend { get { return trendSeries; } }
		#endregion
	}
}

#region NinjaScript generated code. Neither change nor remove.

namespace NinjaTrader.NinjaScript.Indicators
{
	public partial class Indicator : NinjaTrader.Gui.NinjaScript.IndicatorRenderBase
	{
		private ProtectedHL[] cacheProtectedHL;
		public ProtectedHL ProtectedHL(int leftBars, int rightBars, int lookback, bool useM1Intrabar)
		{
			return ProtectedHL(Input, leftBars, rightBars, lookback, useM1Intrabar);
		}

		public ProtectedHL ProtectedHL(ISeries<double> input, int leftBars, int rightBars, int lookback, bool useM1Intrabar)
		{
			if (cacheProtectedHL != null)
				for (int idx = 0; idx < cacheProtectedHL.Length; idx++)
					if (cacheProtectedHL[idx] != null && cacheProtectedHL[idx].LeftBars == leftBars && cacheProtectedHL[idx].RightBars == rightBars && cacheProtectedHL[idx].Lookback == lookback && cacheProtectedHL[idx].UseM1Intrabar == useM1Intrabar && cacheProtectedHL[idx].EqualsInput(input))
						return cacheProtectedHL[idx];
			return CacheIndicator<ProtectedHL>(new ProtectedHL(){ LeftBars = leftBars, RightBars = rightBars, Lookback = lookback, UseM1Intrabar = useM1Intrabar }, input, ref cacheProtectedHL);
		}
	}
}

namespace NinjaTrader.NinjaScript.MarketAnalyzerColumns
{
	public partial class MarketAnalyzerColumn : MarketAnalyzerColumnBase
	{
		public Indicators.ProtectedHL ProtectedHL(int leftBars, int rightBars, int lookback, bool useM1Intrabar)
		{
			return indicator.ProtectedHL(Input, leftBars, rightBars, lookback, useM1Intrabar);
		}

		public Indicators.ProtectedHL ProtectedHL(ISeries<double> input , int leftBars, int rightBars, int lookback, bool useM1Intrabar)
		{
			return indicator.ProtectedHL(input, leftBars, rightBars, lookback, useM1Intrabar);
		}
	}
}

namespace NinjaTrader.NinjaScript.Strategies
{
	public partial class Strategy : NinjaTrader.Gui.NinjaScript.StrategyRenderBase
	{
		public Indicators.ProtectedHL ProtectedHL(int leftBars, int rightBars, int lookback, bool useM1Intrabar)
		{
			return indicator.ProtectedHL(Input, leftBars, rightBars, lookback, useM1Intrabar);
		}

		public Indicators.ProtectedHL ProtectedHL(ISeries<double> input , int leftBars, int rightBars, int lookback, bool useM1Intrabar)
		{
			return indicator.ProtectedHL(input, leftBars, rightBars, lookback, useM1Intrabar);
		}
	}
}

#endregion
