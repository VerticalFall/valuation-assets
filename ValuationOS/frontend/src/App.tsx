import { Route, Routes, useLocation } from "react-router-dom";
import { Sidebar } from "./components/Sidebar";
import Home from "./pages/Home";
import ResearchNew from "./pages/ResearchNew";
import JobDetail from "./pages/JobDetail";
import Reports from "./pages/Reports";
import ReportDetail from "./pages/ReportDetail";
import Leek from "./pages/Leek";
import LeekDay from "./pages/LeekDay";
import Dividend from "./pages/Dividend";
import Settings from "./pages/Settings";

export default function App() {
  const location = useLocation();
  return (
    <div className="min-h-screen bg-paper text-ink font-body">
      <Sidebar />
      <main className="min-[900px]:pl-[232px]">
        <div className="mx-auto w-full max-w-[1180px] px-8 py-10 max-[900px]:px-4 max-[900px]:py-6">
          <div key={location.pathname} className="page-enter">
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/research" element={<ResearchNew />} />
            <Route path="/jobs/:id" element={<JobDetail />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/reports/:id" element={<ReportDetail />} />
            <Route path="/leek" element={<Leek />} />
            <Route path="/leek/:day" element={<LeekDay />} />
            <Route path="/dividend" element={<Dividend />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Home />} />
          </Routes>
          </div>
        </div>
      </main>
    </div>
  );
}
