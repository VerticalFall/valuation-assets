import { Route, Routes, useLocation } from "react-router-dom";
import { Sidebar } from "./components/Sidebar";
import Home from "./pages/Home";
import ResearchNew from "./pages/ResearchNew";
import JobDetail from "./pages/JobDetail";
import Reports from "./pages/Reports";
import Tracking from "./pages/Tracking";
import ReportDetail from "./pages/ReportDetail";
import Intel from "./pages/Intel";
import IntelTimeline from "./pages/IntelTimeline";
import Leek from "./pages/Leek";
import LeekDay from "./pages/LeekDay";
import Volume from "./pages/Volume";
import Macro from "./pages/Macro";
import NationalTeam from "./pages/NationalTeam";
import Dividend from "./pages/Dividend";
import BankValuation from "./pages/BankValuation";
import Settings from "./pages/Settings";

export default function App() {
  const location = useLocation();
  return (
    <div className="min-h-screen bg-paper text-ink font-body">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-[var(--radius-control)] focus:border focus:border-line focus:bg-card focus:px-3 focus:py-2 focus:text-[12.5px] focus:text-ink focus:shadow-pop"
      >
        跳到主要内容
      </a>
      <Sidebar />
      <main id="main-content" tabIndex={-1} className="min-[900px]:pl-[232px] outline-none">
        <div className="mx-auto w-full max-w-[1180px] px-8 py-10 max-[900px]:px-4 max-[900px]:py-6">
          <div key={location.pathname} className="page-enter">
          <Routes>
            <Route path="/" element={<Home />} />
            <Route path="/research" element={<ResearchNew />} />
            <Route path="/jobs/:id" element={<JobDetail />} />
            <Route path="/reports" element={<Reports />} />
            <Route path="/tracking" element={<Tracking />} />
            <Route path="/reports/:id" element={<ReportDetail />} />
            <Route path="/intel" element={<Intel />} />
            <Route path="/intel/timeline" element={<IntelTimeline />} />
            <Route path="/leek" element={<Leek />} />
            <Route path="/leek/:day" element={<LeekDay />} />
            <Route path="/volume" element={<Volume />} />
            <Route path="/macro" element={<Macro />} />
            <Route path="/national-team" element={<NationalTeam />} />
            <Route path="/dividend" element={<Dividend />} />
            <Route path="/banks" element={<BankValuation />} />
            <Route path="/banks/:market/:code" element={<BankValuation />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="*" element={<Home />} />
          </Routes>
          </div>
        </div>
      </main>
    </div>
  );
}
