import { lazy, Suspense, useEffect } from "react";
import { BrowserRouter, Navigate, Route, Routes, useLocation } from "react-router-dom";
import { ErrorBoundary } from "@/components/ErrorBoundary";
import { OfficeLayout } from "@/layout/OfficeLayout";
import { isAdmin, SessionGate, useWho } from "@/lib/session";
import { DRIVER_APP_URL, IS_DRIVER_APP } from "@/lib/sites";

const HomePage = lazy(() => import("@/pages/office/HomePage").then((m) => ({ default: m.HomePage })));
const OrdersPage = lazy(() => import("@/pages/office/OrdersPage").then((m) => ({ default: m.OrdersPage })));
const TrucksPage = lazy(() => import("@/pages/office/TrucksPage").then((m) => ({ default: m.TrucksPage })));
const PlanPage = lazy(() => import("@/pages/office/PlanPage").then((m) => ({ default: m.PlanPage })));
const LivePage = lazy(() => import("@/pages/office/LivePage").then((m) => ({ default: m.LivePage })));
const ProblemsPage = lazy(() => import("@/pages/office/ProblemsPage").then((m) => ({ default: m.ProblemsPage })));
const HistoryPage = lazy(() => import("@/pages/office/HistoryPage").then((m) => ({ default: m.HistoryPage })));
const UsersPage = lazy(() => import("@/pages/office/UsersPage").then((m) => ({ default: m.UsersPage })));
const AccountPage = lazy(() => import("@/pages/office/AccountPage").then((m) => ({ default: m.AccountPage })));
const SummaryPage = lazy(() => import("@/pages/office/SummaryPage").then((m) => ({ default: m.SummaryPage })));
const StopsPage = lazy(() => import("@/pages/driver/StopsPage").then((m) => ({ default: m.StopsPage })));
const MapPage = lazy(() => import("@/pages/driver/MapPage").then((m) => ({ default: m.MapPage })));
const LoadPage = lazy(() => import("@/pages/driver/LoadPage").then((m) => ({ default: m.LoadPage })));
const UnloadPage = lazy(() => import("@/pages/driver/UnloadPage").then((m) => ({ default: m.UnloadPage })));
const ProofPage = lazy(() => import("@/pages/driver/ProofPage").then((m) => ({ default: m.ProofPage })));
const TruckPage = lazy(() => import("@/pages/driver/TruckPage").then((m) => ({ default: m.TruckPage })));
const HelpPage = lazy(() => import("@/pages/driver/HelpPage").then((m) => ({ default: m.HelpPage })));

/** An old /driver link opened on the office site goes to the driver site. */
function ToDriverSite() {
  useEffect(() => { if (DRIVER_APP_URL) window.location.replace(DRIVER_APP_URL + window.location.pathname + window.location.search); }, []);
  return DRIVER_APP_URL ? null : <Navigate to="/" replace />;
}

function DriverRoutes() {
  const { pathname } = useLocation();
  return (
    <ErrorBoundary resetKey={pathname}>
    <Routes>
      <Route path="/driver" element={<StopsPage />} />
      <Route path="/driver/map" element={<MapPage />} />
      <Route path="/driver/load" element={<LoadPage />} />
      <Route path="/driver/unload/:stopId" element={<UnloadPage />} />
      <Route path="/driver/proof/:stopId" element={<ProofPage />} />
      <Route path="/driver/truck" element={<TruckPage />} />
      <Route path="/driver/help" element={<HelpPage />} />
      <Route path="*" element={<Navigate to="/driver" replace />} />
    </Routes>
    </ErrorBoundary>
  );
}

function OfficeRoutes() {
  const admin = isAdmin(useWho());
  return (
    <Routes>
      <Route element={<OfficeLayout />}>
        <Route path="/" element={<HomePage />} />
        <Route path="/orders" element={<OrdersPage />} />
        <Route path="/trucks" element={<TrucksPage />} />
        <Route path="/plan" element={<PlanPage />} />
        <Route path="/live" element={<LivePage />} />
        <Route path="/problems" element={<ProblemsPage />} />
        <Route path="/summary" element={<SummaryPage />} />
        <Route path="/history" element={<HistoryPage />} />
        <Route path="/account" element={<AccountPage />} />
        {admin && <Route path="/users" element={<UsersPage />} />}
      </Route>
      <Route path="/driver/*" element={<ToDriverSite />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}

export function App() {
  return (
    <SessionGate>
      <BrowserRouter>
        <Suspense fallback={<p className="muted" style={{ padding: 16 }}>Loading…</p>}>{IS_DRIVER_APP ? <DriverRoutes /> : <OfficeRoutes />}</Suspense>
      </BrowserRouter>
    </SessionGate>
  );
}
