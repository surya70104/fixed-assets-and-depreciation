import { useState } from "react";
import Tabs, { type TabKey } from "./components/Tabs";
import TopBar from "./components/TopBar";
import BlocksScreen from "./screens/BlocksScreen";
import CwipScreen from "./screens/CwipScreen";
import Pass2Screen from "./screens/Pass2Screen";
import ReconciliationScreen from "./screens/ReconciliationScreen";
import RegisterScreen from "./screens/RegisterScreen";
import VerificationScreen from "./screens/VerificationScreen";
import { SessionProvider, useSession } from "./session";

function Screens() {
  const [tab, setTab] = useState<TabKey>("register");
  const { userId } = useSession();
  return (
    <>
      <TopBar />
      <Tabs active={tab} onChange={setTab} />
      <main key={userId}>
        {tab === "register" && <RegisterScreen />}
        {tab === "blocks" && <BlocksScreen />}
        {tab === "reconciliation" && <ReconciliationScreen />}
        {tab === "verification" && <VerificationScreen />}
        {tab === "cwip" && <CwipScreen />}
        {tab === "outputs" && <Pass2Screen tab={tab} />}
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
