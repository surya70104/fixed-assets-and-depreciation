import { useState } from "react";
import ErrorBoundary from "./components/ErrorBoundary";
import { Banner } from "./components/ui";
import Tabs, { type TabKey } from "./components/Tabs";
import TopBar from "./components/TopBar";
import BlocksScreen from "./screens/BlocksScreen";
import CwipScreen from "./screens/CwipScreen";
import OutputsScreen from "./screens/OutputsScreen";
import ReconciliationScreen from "./screens/ReconciliationScreen";
import RegisterScreen from "./screens/RegisterScreen";
import VerificationScreen from "./screens/VerificationScreen";
import { SessionProvider, useSession } from "./session";

function Screens() {
  const [tab, setTab] = useState<TabKey>("register");
  const { loadError } = useSession();
  return (
    <>
      <TopBar />
      <Tabs active={tab} onChange={setTab} />
      <main>
        {loadError && <Banner tone="bad" title="Could not load your companies">{loadError}</Banner>}
        <ErrorBoundary key={tab}>
          {tab === "register" && <RegisterScreen />}
          {tab === "blocks" && <BlocksScreen />}
          {tab === "reconciliation" && <ReconciliationScreen />}
          {tab === "verification" && <VerificationScreen />}
          {tab === "cwip" && <CwipScreen />}
          {tab === "outputs" && <OutputsScreen />}
        </ErrorBoundary>
      </main>
    </>
  );
}

export default function App() {
  return (
    <SessionProvider>
      <div className="app">
        <Screens />
      </div>
    </SessionProvider>
  );
}
