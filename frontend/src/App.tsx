import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { OfficeLayout } from "@/layout/OfficeLayout";
import { SessionGate } from "@/lib/session";
import { HomePage } from "@/pages/office/HomePage";
import { OrdersPage } from "@/pages/office/OrdersPage";
import { TrucksPage } from "@/pages/office/TrucksPage";
import { PlanPage } from "@/pages/office/PlanPage";
import { LivePage } from "@/pages/office/LivePage";
import { ProblemsPage } from "@/pages/office/ProblemsPage";
import { SummaryPage } from "@/pages/office/SummaryPage";
import { StopsPage } from "@/pages/driver/StopsPage";
import { MapPage } from "@/pages/driver/MapPage";
import { LoadPage } from "@/pages/driver/LoadPage";
import { UnloadPage } from "@/pages/driver/UnloadPage";
import { ProofPage } from "@/pages/driver/ProofPage";
import { TruckPage } from "@/pages/driver/TruckPage";
import { HelpPage } from "@/pages/driver/HelpPage";

/** Every screen and its address. Office screens share the side menu; driver screens share the phone frame. */
export function App() {
  return (
    <SessionGate>
      <BrowserRouter>
        <Routes>
          <Route element={<OfficeLayout />}>
            <Route path="/" element={<HomePage />} />
            <Route path="/orders" element={<OrdersPage />} />
            <Route path="/trucks" element={<TrucksPage />} />
            <Route path="/plan" element={<PlanPage />} />
            <Route path="/live" element={<LivePage />} />
            <Route path="/problems" element={<ProblemsPage />} />
            <Route path="/summary" element={<SummaryPage />} />
          </Route>
          <Route path="/driver" element={<StopsPage />} />
          <Route path="/driver/map" element={<MapPage />} />
          <Route path="/driver/load" element={<LoadPage />} />
          <Route path="/driver/unload/:stopNumber" element={<UnloadPage />} />
          <Route path="/driver/proof/:stopNumber" element={<ProofPage />} />
          <Route path="/driver/truck" element={<TruckPage />} />
          <Route path="/driver/help" element={<HelpPage />} />
          <Route path="*" element={<Navigate to="/" replace />} />
        </Routes>
      </BrowserRouter>
    </SessionGate>
  );
}
