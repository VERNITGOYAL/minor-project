import { AlertCircle, FileText, LoaderCircle, Sparkles, Target } from "lucide-react";
import PaperSelection from "../../components/research/PaperSelection";
import {
  runResearchAnalysis,
  setGapPaperIds,
  useResearchStore,
} from "../../store/researchStore";
import { usePaperStore } from "../../store/paperStore";

function ResearchGaps() {
  const { papers } = usePaperStore();
  const { analysis, paperIds, gapPaperIds, loading, error } = useResearchStore();
  const availableIds = new Set(papers.map((paper) => paper.id));
  const selectedIds = gapPaperIds.filter((id) => availableIds.has(id));
  const isCurrent = selectedIds.length >= 2
    && selectedIds.length === paperIds.length
    && selectedIds.every((id, index) => id === paperIds[index]);
  const result = isCurrent ? analysis : null;
  const gaps = result?.gaps.gaps || [];
  const suggestions = result?.gaps.suggestions || [];

  async function analyze() {
    try {
      await runResearchAnalysis(selectedIds);
    } catch {
      // The store exposes the error for this page.
    }
  }

  return (
    <section className="px-4 pb-10 sm:px-8 lg:px-10">
      <div className="py-8 sm:py-10">
        <div className="mb-8 flex flex-wrap items-start justify-between gap-5">
          <div className="flex items-start gap-4">
            <div className="grid h-12 w-12 place-items-center rounded-xl bg-[#eeedfb] text-[#7272ad]">
              <Sparkles size={23} />
            </div>
            <div>
              <p className="text-[10px] font-extrabold tracking-[1.4px] text-[#7272ad]">SYNTHESIZE THE FIELD</p>
              <h1 className="mt-2 text-3xl font-bold text-[#173c5d]">Research gap analysis</h1>
              <p className="mt-2 max-w-2xl text-sm text-[#788598]">
                Compare evidence across your papers and discover related literature.
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={analyze}
            disabled={selectedIds.length < 2 || loading}
            className="inline-flex items-center gap-2 bg-[#173c5d] px-4 py-3 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading ? <LoaderCircle size={15} className="animate-spin" /> : <Sparkles size={15} />}
            {loading ? "Analyzing papers..." : result ? "Refresh analysis" : "Analyze selected papers"}
          </button>
        </div>

        <PaperSelection
          papers={papers}
          selectedIds={selectedIds}
          onChange={setGapPaperIds}
          minimumSelection={2}
        />

        <div className="mb-6 grid gap-3 sm:grid-cols-3">
          <Metric label="PAPERS SELECTED" value={selectedIds.length} />
          <Metric label="EVIDENCE-BACKED GAPS" value={gaps.length} />
          <Metric label="PAPERS RANKED" value={result?.discovery.results.length || 0} />
        </div>

        {error ? <Notice>{error}</Notice> : null}
        {!papers.length ? (
          <EmptyState
            title="No papers available"
            description="Upload research papers first to identify evidence-backed research gaps."
          />
        ) : selectedIds.length < 2 ? (
          <EmptyState
            title={selectedIds.length === 1 ? "Select one more paper" : "Choose at least 2 papers"}
            description="Research gap analysis needs at least two selected papers to compare evidence across studies."
          />
        ) : !result ? (
          <EmptyState
            title="Ready to analyze your research"
            description="Run the analysis to search academic sources, compare findings and surface supported research gaps."
          />
        ) : (
          <div className="grid gap-8">
            <section>
              <div className="mb-4 flex items-center gap-2">
                <Target size={17} className="text-[#398798]" />
                <h2 className="text-lg font-bold text-[#405369]">Evidence-backed research gaps</h2>
              </div>
              {gaps.length ? (
                <div className="grid gap-3">
                  {gaps.map((gap) => (
                    <article key={gap.id} className="border-y border-[#e1e7ec] bg-white p-5">
                      <div className="flex flex-wrap items-start justify-between gap-3">
                        <div>
                          <span className="text-[10px] font-extrabold uppercase tracking-wide text-[#398798]">{gap.type.replaceAll("_", " ")}</span>
                          <h3 className="mt-1 text-base font-bold text-[#173c5d]">{gap.title}</h3>
                        </div>
                        <span className="bg-[#edf6f5] px-2.5 py-1 text-[10px] font-bold text-[#398798]">
                          {Math.round(gap.confidence * 100)}% confidence
                        </span>
                      </div>
                      <p className="mt-3 text-sm leading-relaxed text-[#65768a]">{gap.description}</p>
                      {gap.evidence.map((evidence) => (
                        <blockquote key={evidence.evidence_id} className="mt-4 border-l-2 border-[#9bc9c9] bg-[#f7faf9] px-4 py-3 text-xs leading-relaxed text-[#65768a]">
                          “{evidence.quote}”
                          <cite className="mt-2 block not-italic text-[10px] font-semibold text-[#398798]">
                            {evidence.paper_title} · {evidence.category.replaceAll("_", " ")}
                          </cite>
                        </blockquote>
                      ))}
                    </article>
                  ))}
                </div>
              ) : (
                <EmptyState title="No supported gaps found" description="The analysis did not find enough verified evidence to report a research gap." />
              )}
            </section>

            {suggestions.length ? (
              <section>
                <h2 className="mb-3 text-lg font-bold text-[#405369]">Unverified future directions</h2>
                <p className="mb-3 text-xs text-[#8997a6]">These are suggestions, not evidence-backed findings.</p>
                <div className="grid gap-3">
                  {suggestions.map((suggestion) => (
                    <article key={suggestion.id} className="border-y border-[#e1e7ec] bg-white p-5">
                      <h3 className="text-sm font-bold text-[#173c5d]">{suggestion.title}</h3>
                      <p className="mt-2 text-sm text-[#65768a]">{suggestion.description}</p>
                    </article>
                  ))}
                </div>
              </section>
            ) : null}
            {result.gaps.warnings.length ? <Notice>{result.gaps.warnings.join(" ")}</Notice> : null}
          </div>
        )}
      </div>
    </section>
  );
}

function Metric({ label, value }) {
  return (
    <div className="border-y border-[#e1e7ec] bg-white p-4">
      <span className="text-[10px] font-extrabold tracking-[1px] text-[#9aa7b6]">{label}</span>
      <strong className="mt-2 block text-2xl text-[#173c5d]">{value}</strong>
    </div>
  );
}

function EmptyState({ title, description }) {
  return (
    <div className="border-y border-[#e1e7ec] bg-white px-5 py-12 text-center">
      <FileText size={28} className="mx-auto text-[#9aa7b6]" />
      <h2 className="mt-4 text-sm font-bold text-[#405369]">{title}</h2>
      <p className="mx-auto mt-2 max-w-lg text-xs leading-relaxed text-[#8997a6]">{description}</p>
    </div>
  );
}

function Notice({ children }) {
  return (
    <div role="alert" className="mb-5 flex items-start gap-2 border border-[#f1d2c8] bg-[#fff8f5] p-3 text-xs leading-relaxed text-[#9b5948]">
      <AlertCircle size={15} className="mt-0.5 shrink-0" />
      {children}
    </div>
  );
}

export default ResearchGaps;
