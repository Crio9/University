import type { ReactNode } from "react";

export function Header({ children }: { children?: ReactNode }) {
  return <header className="topbar">
    <div className="container topbar-inner">
      <span className="wordmark">Площадка<span>.</span></span>
      {children || <span className="muted">ДГТУ · Ростов-на-Дону</span>}
    </div>
  </header>;
}

