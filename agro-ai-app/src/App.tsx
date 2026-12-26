import { lazy, Suspense, useCallback, useEffect, useState } from "react";
import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import { AppProvider, useApp } from "./lib/AppContext";
import { AuthProvider, useAuth } from "./lib/useAuth";
import { DesktopHeader, Sidebar, TopBar, BottomNav } from "./components/Shell";
import Login from "./pages/Login";
import Home from "./pages/Home";
import Welcome from "./pages/Welcome";

import ErrorBoundary from "./components/ErrorBoundary";

const AuthCallback = lazy(() => import("./pages/AuthCallback"));
const Onboarding = lazy(() => import("./pages/Onboarding"));
const FarmerProfile = lazy(() => import("./pages/FarmerProfile"));
const Diagnose = lazy(() => import("./pages/Diagnose"));
const AgroGPT = lazy(() => import("./pages/AgroGPT"));
const Weather = lazy(() => import("./pages/Weather"));
const Market = lazy(() => import("./pages/Market"));
const PestRadar = lazy(() => import("./pages/PestRadar"));
const More = lazy(() => import("./pages/More"));
const ComingSoon = lazy(() => import("./pages/ComingSoon"));
const Transport = lazy(() => import("./pages/Transport"));
const TransportBooking = lazy(() => import("./pages/TransportBooking"));
const TransportBook = lazy(() => import("./pages/TransportBook"));
const DriverMode = lazy(() => import("./pages/DriverMode"));
const Schemes = lazy(() => import("./pages/Schemes"));
const About = lazy(() => import("./pages/About"));
const Plans = lazy(() => import("./pages/Plans"));
const DroneServices = lazy(() => import("./pages/DroneServices"));
const InputsCompare = lazy(() => import("./pages/InputsCompare"));
const Mart = lazy(() => import("./pages/Mart"));
const MartSeller = lazy(() => import("./pages/MartSeller"));
const MartCart = lazy(() =>
  import("./pages/MartOrders").then((module) => ({ default: module.MartCart })),
);
const MartHelp = lazy(() =>
  import("./pages/MartOrders").then((module) => ({ default: module.MartHelp })),
);
const MartSellerOrders = lazy(() => import("./pages/MartSellerOrders"));
const MartOrderDetail = lazy(() =>
  import("./pages/MartOrders").then((module) => ({
    default: module.MartOrderDetail,
  })),
);
const MartOrderList = lazy(() =>
  import("./pages/MartOrders").then((module) => ({
    default: module.MartOrderList,
  })),
);

function RouteLoading() {
  return (
    <div role="status" className="min-h-32 p-6 text-center text-sm text-forest">
      Loading...
    </div>
  );
}

function hasOAuthUrlParams(): boolean {
  const search = window.location.search || "";
  const hash = window.location.hash || "";
  return (
    window.location.pathname === "/auth/callback" ||
    search.includes("code=") ||
    search.includes("error=") ||
    search.includes("error_description=") ||
    hash.includes("access_token=") ||
    hash.includes("error=") ||
    hash.includes("error_description=")
  );
}

function MainLayout() {
  const { language } = useApp(); // re-renders everything below when the language is switched
  const location = useLocation();
  return (
    <div key={language} className="min-h-screen bg-cream lg:grid lg:grid-cols-[260px_minmax(0,1fr)]">
      <Sidebar />
      <div className="min-w-0">
        <div className="lg:hidden">
          <TopBar />
        </div>
        <DesktopHeader />
        <main className="mx-auto w-full max-w-[720px] pb-24 lg:max-w-[1180px] lg:px-8 lg:pb-12">
          <ErrorBoundary resetKey={location.pathname}>
          <Suspense fallback={<RouteLoading />}>
            <Routes>
              <Route path="/" element={<Home />} />
              <Route path="/diagnose" element={<Diagnose />} />
              <Route path="/agro-gpt" element={<AgroGPT />} />
              <Route path="/weather" element={<Weather />} />
              <Route path="/market" element={<Market />} />
              <Route path="/inputs" element={<InputsCompare />} />
              <Route path="/mart" element={<Mart />} />
              <Route path="/mart/seller" element={<MartSeller />} />
              <Route path="/mart/seller/orders" element={<MartSellerOrders />} />
              <Route path="/mart/cart" element={<MartCart />} />
              <Route path="/mart/orders" element={<MartOrderList />} />
              <Route path="/mart/orders/:id" element={<MartOrderDetail />} />
              <Route path="/mart/help" element={<MartHelp />} />
              <Route path="/pest-radar" element={<PestRadar />} />
              <Route path="/more" element={<More />} />
              <Route path="/coming-soon/:key" element={<ComingSoon />} />
              <Route path="/transport" element={<Transport />} />
              <Route path="/transport/book" element={<TransportBook />} />
              <Route path="/transport/:id" element={<TransportBooking />} />
              <Route path="/driver" element={<DriverMode />} />
              <Route path="/drone-services" element={<DroneServices />} />
              <Route path="/profile" element={<FarmerProfile />} />
              <Route path="/schemes" element={<Schemes />} />
              <Route path="/about" element={<About />} />
              <Route path="/plans" element={<Plans />} />
              <Route path="/login" element={<Navigate to="/" replace />} />
              <Route path="*" element={<Navigate to="/" replace />} />
            </Routes>
          </Suspense>
          </ErrorBoundary>
        </main>
      </div>
      <div className="fixed inset-x-0 bottom-0 z-20 lg:hidden">
        <BottomNav />
      </div>
    </div>
  );
}

function AuthenticatedRoutes() {
  return (
    <Suspense fallback={<RouteLoading />}>
      <Routes>
        <Route path="/auth/callback" element={<AuthCallback />} />
        <Route path="/onboarding" element={<Onboarding />} />
        <Route path="/*" element={<MainLayout />} />
      </Routes>
    </Suspense>
  );
}

function RedirectToLoginWithReturn() {
  const location = useLocation();
  useEffect(() => {
    const full = `${location.pathname}${location.search}`;
    if (
      full &&
      full !== "/" &&
      full !== "/login" &&
      !full.startsWith("/auth/callback")
    ) {
      try {
        sessionStorage.setItem("agro_return_to", full);
      } catch {
        // ignore
      }
    }
  }, [location.pathname, location.search]);

  return <Navigate to="/login" replace />;
}

function AppRouter() {
  const { status } = useAuth();
  const [showSplash, setShowSplash] = useState<boolean>(() => {
    if (hasOAuthUrlParams()) return false;
    try {
      return sessionStorage.getItem("agro_splash_shown") !== "1";
    } catch {
      return false;
    }
  });

  const closeSplash = useCallback(() => setShowSplash(false), []);

  // Never show splash or login, and never redirect while auth status is loading
  if (status === "loading") {
    return (
      <div className="min-h-screen flex flex-col items-center justify-center bg-cream text-forest text-sm gap-2">
        <div className="w-8 h-8 border-3 border-forest border-t-transparent rounded-full animate-spin" />
        <span className="font-semibold text-xs">Signing you in…</span>
      </div>
    );
  }

  if (status === "signedOut") {
    if (showSplash && !hasOAuthUrlParams()) {
      return <Welcome onDone={closeSplash} />;
    }

    return (
      <AppProvider>
        <Suspense fallback={<RouteLoading />}>
          <Routes>
            <Route path="/auth/callback" element={<AuthCallback />} />
            <Route path="/login" element={<Login />} />
            <Route path="/" element={<Navigate to="/login" replace />} />
            <Route path="*" element={<RedirectToLoginWithReturn />} />
          </Routes>
        </Suspense>
      </AppProvider>
    );
  }

  return (
    <AppProvider>
      <AuthenticatedRoutes />
    </AppProvider>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppRouter />
    </AuthProvider>
  );
}
