import { Navigate, NavLink, Route, Routes, useLocation, useNavigate } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { Btn } from "./components/ui";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import ExamPage from "./pages/ExamPage";
import ReviewWorkspace from "./pages/ReviewWorkspace";
import StudentResults from "./pages/StudentResults";
import StudentResultView from "./pages/StudentResultView";

function TopBar() {
  const { user, logout } = useAuth();
  const nav = useNavigate();
  if (!user) return null;
  return (
    <>
      <header className="topbar">
        <NavLink to={user.role === "student" ? "/results" : "/"} className="brand" aria-label="Mira Agent home">
          <img className="brand-mark" src="/brand/mira-logo-128.png" alt="" />
          <img className="brand-word" src="/brand/mira-wordmark-120.png" alt="Mira Agent" />
        </NavLink>
        <nav className="topnav">
          {user.role === "student" ? <NavLink to="/results">My results</NavLink> : <NavLink to="/" end>Dashboard</NavLink>}
        </nav>
        <div className="user">
          <span className="who">{user.name}</span>
          <span className="role">{user.role}</span>
        </div>
        <Btn variant="ghost" size="sm" href="/login" newTab>
          {user.role === "student" ? "Teacher sign-in" : "Student sign-in"}
        </Btn>
        <Btn variant="ghost" size="sm" onClick={async () => { await logout(); nav("/login"); }}>Sign out</Btn>
      </header>
    </>
  );
}

function Routed() {
  const { user, loading } = useAuth();
  const { pathname } = useLocation();
  if (loading) return <div className="empty">Loading…</div>;
  if (!user)
    return (
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
  // The sign-in page stays reachable while signed in, so a second tab can sign in to the other side.
  if (pathname === "/login") return <Login />;
  if (user.role === "student")
    return (
      <>
        <TopBar />
        <Routes>
          <Route path="/results" element={<StudentResults />} />
          <Route path="/results/:rid" element={<StudentResultView />} />
          <Route path="*" element={<Navigate to="/results" replace />} />
        </Routes>
      </>
    );
  return (
    <>
      <TopBar />
      <Routes>
        <Route path="/" element={<Dashboard />} />
        <Route path="/exams/:examId/*" element={<ExamPage />} />
        <Route path="/review/:sid" element={<ReviewWorkspace />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Routes>
    </>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <Routed />
    </AuthProvider>
  );
}
