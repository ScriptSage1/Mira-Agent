import { Navigate, NavLink, Route, Routes, useNavigate } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import Login from "./pages/Login";
import Dashboard from "./pages/Dashboard";
import ExamPage from "./pages/ExamPage";
import ReviewWorkspace from "./pages/ReviewWorkspace";
import StudentResults from "./pages/StudentResults";
import StudentResultView from "./pages/StudentResultView";

function TopBar() {
  const { user, config, logout } = useAuth();
  const nav = useNavigate();
  if (!user) return null;
  return (
    <>
      {config?.demo_mode && user.role !== "student" ? (
        <div className="demo-strip">
          DEMO MODE: no AI model is configured. Marks come from keyword overlap and are not AI judgements.
        </div>
      ) : null}
      <header className="topbar">
        <NavLink to="/" className="brand" aria-label="Mira Agent home">
          <img className="brand-mark" src="/brand/mira-logo-128.png" alt="" />
          <img className="brand-word" src="/brand/mira-wordmark-120.png" alt="Mira Agent" />
        </NavLink>
        <nav>
          {user.role === "student" ? <NavLink to="/results">My results</NavLink> : <NavLink to="/" end>Examinations</NavLink>}
        </nav>
        <span className="muted small">
          {user.name} · {user.role}
        </span>
        <button
          className="small"
          onClick={async () => {
            await logout();
            nav("/login");
          }}
        >
          Sign out
        </button>
      </header>
    </>
  );
}

function Routed() {
  const { user, loading } = useAuth();
  if (loading) return <div className="empty">Loading…</div>;
  if (!user)
    return (
      <Routes>
        <Route path="/login" element={<Login />} />
        <Route path="*" element={<Navigate to="/login" replace />} />
      </Routes>
    );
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
