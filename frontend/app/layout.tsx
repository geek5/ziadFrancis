import type { Metadata } from 'next';
import Link from 'next/link';
import './globals.css';

export const metadata: Metadata = {
  title: 'Algo Backtest — ICT / SMC / Wyckoff',
  description: 'Backtesting and chart analysis platform',
};

const NAV = [
  { href: '/', label: 'Viewer' },
  { href: '/backtests', label: 'Backtests' },
  { href: '/trades', label: 'Trades' },
  { href: '/replay', label: 'Replay' },
  { href: '/optimizer', label: 'Optimizer' },
];

export default function RootLayout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body className="min-h-screen bg-base text-[13px] text-slate-200 antialiased">
        <header className="border-b border-line bg-panel/80 backdrop-blur">
          <div className="mx-auto flex h-12 max-w-[1800px] items-center gap-6 px-4">
            <Link href="/" className="flex items-center gap-2 font-mono text-accent">
              <span className="inline-block h-3 w-3 rotate-45 rounded-[2px] bg-accent" />
              <span className="text-[13px] tracking-widest">SMARTMONEY.LAB</span>
            </Link>
            <nav className="flex items-center gap-1">
              {NAV.map((item) => (
                <Link
                  key={item.href}
                  href={item.href}
                  className="rounded px-3 py-1.5 text-[12px] text-muted transition hover:bg-panel2 hover:text-slate-100"
                >
                  {item.label}
                </Link>
              ))}
            </nav>
            <div className="ml-auto font-mono text-[11px] text-muted">MNQ · 15s · NY time</div>
          </div>
        </header>
        <main className="mx-auto max-w-[1800px] px-4 py-4">{children}</main>
      </body>
    </html>
  );
}
