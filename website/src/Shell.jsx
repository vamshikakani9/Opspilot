import { Link, useNavigate } from "react-router-dom";
import { useAuth } from "./auth.jsx";

/** The floating glass navigation bar with the sign-in state; the Pre-order button uses dark text on lime like every lime button. */
function Header() {
  const { user, signOut } = useAuth();
  const go = useNavigate();
  return (
    <header className="topbar">
      <div className="nav">
        <Link to="/" className="logo" aria-label="Lumo home">lumo<span>.</span></Link>
        <nav aria-label="Main" className="nav-links">
          <Link to="/#glasses">Glasses</Link>
          <Link to="/#plans">Lumo AI Pro</Link>
          <Link to="/#how">How it works</Link>
          <Link to="/help">Help</Link>
          <Link to="/help/delivery-times-and-tracking">Track order</Link>
        </nav>
        <div className="nav-end">
          {user ? (
            <>
              <Link to="/tickets" className="nav-link-end">My tickets</Link>
              <button type="button" className="nav-btn" onClick={async () => { await signOut(); go("/"); }}>Sign out</button>
            </>
          ) : (
            <Link to="/signin" className="nav-link-end">Sign in</Link>
          )}
          <Link to="/#plans" className="pill p-lime nav-cta">Pre-order</Link>
        </div>
      </div>
    </header>
  );
}

/** The dark footer bar used on every page except the home page's large wordmark footer. */
function SmallFooter() {
  return (
    <footer className="foot-small">
      <div className="foot-inner">
        <span className="foot-logo">lumo.</span>
        <Link to="/help">Help centre</Link>
        <Link to="/help/delivery-times-and-tracking">Track order</Link>
        <Link to="/help/privacy-and-the-camera-light">Privacy</Link>
        <span className="foot-note">© 2026 Lumo, a fictional demo brand</span>
      </div>
    </footer>
  );
}

/** Wraps a page with the header and footer. theme is "dark" (home) or "light" (cream pages); light pages get a dark focus ring. */
export default function Shell({ theme = "light", footer = "small", children }) {
  return (
    <div className={`shell ${theme}`}>
      <a href="#content" className="skip">Skip to content</a>
      <Header />
      <div id="content">{children}</div>
      {footer === "small" && <SmallFooter />}
    </div>
  );
}
