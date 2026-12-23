import { Link, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { useAuth } from "./auth.jsx";
import Shell from "./Shell.jsx";
import HelpArticle from "./pages/HelpArticle.jsx";
import HelpCentre from "./pages/HelpCentre.jsx";
import Account from "./pages/Account.jsx";
import ForgotPassword from "./pages/ForgotPassword.jsx";
import Home from "./pages/Home.jsx";
import Orders from "./pages/Orders.jsx";
import MyTickets from "./pages/MyTickets.jsx";
import RaiseTicket from "./pages/RaiseTicket.jsx";
import ResetPassword from "./pages/ResetPassword.jsx";
import SignIn from "./pages/SignIn.jsx";
import SignUp from "./pages/SignUp.jsx";
import TicketDetail from "./pages/TicketDetail.jsx";

/** Shows a page only to a signed-in customer; otherwise sends them to sign in and brings them back here afterwards. */
function RequireAuth({ children }) {
  const { user } = useAuth();
  const here = useLocation();
  if (user === undefined) return <Shell theme="light"><main className="wrap"><p role="status">Loading…</p></main></Shell>;
  if (user === null) return <Navigate to={`/signin?next=${encodeURIComponent(here.pathname)}`} replace />;
  return children;
}

/** The page for an address that does not exist. */
function NotFound() {
  return (
    <Shell theme="light">
      <main className="wrap narrow">
        <h1 className="h-page">Page not found</h1>
        <p className="art-lead">That page doesn't exist. Try the <Link to="/help">help centre</Link>.</p>
      </main>
    </Shell>
  );
}

/** The site's routes. */
export default function App() {
  return (
    <Routes>
      <Route path="/" element={<Home />} />
      <Route path="/help" element={<HelpCentre />} />
      <Route path="/help/:slug" element={<HelpArticle />} />
      <Route path="/signin" element={<SignIn />} />
      <Route path="/signup" element={<SignUp />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route path="/orders" element={<RequireAuth><Orders /></RequireAuth>} />
      <Route path="/account" element={<RequireAuth><Account /></RequireAuth>} />
      <Route path="/tickets/new" element={<RequireAuth><RaiseTicket /></RequireAuth>} />
      <Route path="/tickets" element={<RequireAuth><MyTickets /></RequireAuth>} />
      <Route path="/tickets/:id" element={<RequireAuth><TicketDetail /></RequireAuth>} />
      <Route path="*" element={<NotFound />} />
    </Routes>
  );
}
