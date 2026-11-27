import { Banner } from "../components/ui";
import CaroPack from "./CaroPack";

/** Screen 6. The CARO pack is built; the other outputs are added in later stages. */
export default function OutputsScreen() {
  return (
    <div className="stack">
      <Banner tone="info" title="Outputs: the CARO 3(i) pack is ready">
        The Schedule III note (with the CWIP and intangibles ageing and the title-deed disclosure) and the deferred tax bridge are not built yet.
      </Banner>
      <CaroPack />
    </div>
  );
}
