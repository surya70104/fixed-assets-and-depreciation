import { api } from "../api";
import { ErrorBanner, Loading, Money, Section } from "../components/ui";
import { fyLabel } from "../format";
import { useAsync } from "../hooks";
import { useSession } from "../session";

/** How revaluations and impairments move this asset's books figures in the selected year, on each basis. */
export default function ValueEffects({ assetId }: { assetId: number }) {
  const { fy } = useSession();
  const book = useAsync(() => api.assetBook(assetId, fy), [assetId, fy]);
  return (
    <Section title={`Books figures after value changes, ${fyLabel(fy)}`}>
      <ErrorBanner error={book.error} />
      {!book.data ? (book.loading ? <Loading what="Working out the figures" /> : null) : (
        <div className="table-wrap">
          <table aria-label="Value change effects">
            <thead><tr><th>Basis</th><th className="r">Opening</th><th className="r">Additions</th><th className="r">Revaluation</th><th className="r">Impairment</th><th className="r">Depreciation</th><th className="r">Disposals</th><th className="r">Closing</th></tr></thead>
            <tbody>
              {book.data.bases.map(({ basis, line }) => (
                <tr key={basis}>
                  <td>{basis === "schedule_ii" ? "Schedule II" : "Ind AS 16"}</td>
                  <td className="r"><Money value={line.opening_wdv} /></td><td className="r"><Money value={line.additions} /></td>
                  <td className="r"><Money value={line.revaluation_change} brackets /></td><td className="r"><Money value={line.impairment} /></td>
                  <td className="r"><Money value={line.charge} /></td><td className="r"><Money value={line.disposals} /></td>
                  <td className="r strong"><Money value={line.closing_wdv} /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      <p className="hint">Closing = opening + additions + revaluation − impairment − depreciation − disposals. Figures in brackets are decreases. The income-tax block is not affected.</p>
    </Section>
  );
}
