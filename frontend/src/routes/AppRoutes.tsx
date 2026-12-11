import { Route, Routes } from 'react-router-dom';
import { AdminShell } from '@/components/layout/AdminShell';
import { PassengerShell } from '@/components/layout/PassengerShell';
import { AlertsPage } from '@/features/admin/AlertsPage';
import { DeadlocksPage } from '@/features/admin/DeadlocksPage';
import { InvariantsPage } from '@/features/admin/InvariantsPage';
import { MetricsPage } from '@/features/admin/MetricsPage';
import { RunDetailPage } from '@/features/admin/RunDetailPage';
import { RunsPage } from '@/features/admin/RunsPage';
import { StrategyPage } from '@/features/admin/StrategyPage';
import { AccountPage } from '@/features/auth/AccountPage';
import { RequireAuth, RequireRole } from '@/features/auth/guards';
import { LoginPage } from '@/features/auth/LoginPage';
import { RegisterPage } from '@/features/auth/RegisterPage';
import { PassengersPage } from '@/features/booking/PassengersPage';
import { PaymentPage } from '@/features/booking/PaymentPage';
import { WaitlistPage } from '@/features/booking/WaitlistPage';
import { BookingPage } from '@/features/bookings/BookingPage';
import { BookingsPage } from '@/features/bookings/BookingsPage';
import { PnrPage } from '@/features/pnr/PnrPage';
import { SearchPage } from '@/features/search/SearchPage';
import { SeatMapPage } from '@/features/seatmap/SeatMapPage';
import { AdminHome, HomePage, NotFoundPage } from './pages';

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<LoginPage />} />
      <Route path="/register" element={<RegisterPage />} />

      <Route element={<PassengerShell />}>
        <Route index element={<HomePage />} />
        <Route path="search" element={<SearchPage />} />
        <Route path="runs/:runId/seats" element={<SeatMapPage />} />
        <Route path="pnr" element={<PnrPage />} />
        <Route element={<RequireAuth />}>
          <Route path="bookings" element={<BookingsPage />} />
          <Route path="booking/:pnr" element={<BookingPage />} />
          <Route path="book/waitlist" element={<WaitlistPage />} />
          <Route path="book/:holdId/passengers" element={<PassengersPage />} />
          <Route path="book/:holdId/pay" element={<PaymentPage />} />
          <Route path="account" element={<AccountPage />} />
        </Route>
      </Route>

      <Route element={<RequireRole roles={['ADMIN', 'OPS']} />}>
        <Route path="admin" element={<AdminShell />}>
          <Route index element={<AdminHome />} />
          <Route path="runs" element={<RunsPage />} />
          <Route path="runs/:runId" element={<RunDetailPage />} />
          <Route path="strategy" element={<StrategyPage />} />
          <Route path="metrics" element={<MetricsPage />} />
          <Route path="alerts" element={<AlertsPage />} />
          <Route path="deadlocks" element={<DeadlocksPage />} />
          <Route path="invariants" element={<InvariantsPage />} />
        </Route>
      </Route>

      <Route path="*" element={<NotFoundPage />} />
    </Routes>
  );
}
