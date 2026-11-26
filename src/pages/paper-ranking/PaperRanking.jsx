import { useMemo } from "react";
import { AlertCircle, ExternalLink, LoaderCircle, Sparkles, Trophy } from "lucide-react";
import PaperSelection from "../../components/research/PaperSelection";
import {
  runResearchAnalysis,
  setRankPaperIds,
  useResearchStore,
} from "../../store/researchStore";
import { usePaperStore } from "../../store/paperStore";

function PaperRanking() {
  const { papers } = usePaperStore();
  const { analysis, paperIds, rankPaperIds, loading, error } = useResearchStore();
  const currentIds = useMemo(() => papers.map((paper) => paper.id), [papers]);
  const availableIds = new Set(currentIds);
  const selectedIds = rankPaperIds.filter((id) => availableIds.has(id));
  const isCurrent = selectedIds.length > 0
    && selectedIds.length === paperIds.length
    && selectedIds.every((id, index) => id === paperIds[index]);
  const results = isCurrent ? analysis?.discovery.results || [] : [];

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
        <div className="mb-7 flex flex-wrap items-start justify-between gap-5">
          <div>
            <p className="text-[10px] font-extrabold tracking-[1.4px] text-[#64a9b0]">FIND THE MOST RELEVANT LITERATURE</p>
            <h1 className="mt-2 text-3xl font-bold text-[#173c5d]">Paper ranking</h1>
            <p className="mt-2 max-w-2xl text-sm text-[#788598]">Rank related academic papers against your uploaded research, with transparent relevance scores.</p>
          </div>
          <button
            type="button"
            onClick={analyze}
            disabled={!selectedIds.length || loading}
            className="inline-flex items-center gap-2 bg-[#173c5d] px-4 py-3 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading ? <LoaderCircle size={15} className="animate-spin" /> : <Sparkles size={15} />}
            {loading ? "Searching and ranking..." : results.length ? "Refresh ranking" : "Rank papers for selection"}
          </button>
        </div>

        <PaperSelection
          papers={papers}
          selectedIds={selectedIds}
          onChange={setRankPaperIds}
        />

        {error ? <div role="alert" className="mb-5 flex gap-2 border border-[#f1d2c8] bg-[#fff8f5] p-3 text-xs text-[#9b5948]"><AlertCircle size={15} />{error}</div> : null}
        {!papers.length ? (
          <EmptyRanking title="Upload papers to start" description="Your papers provide the research context used to search and rank related publications." />
        ) : !selectedIds.length ? (
          <EmptyRanking title="Choose papers to rank against" description="Select one or more papers above. Only your selection will be used to find related research." />
        ) : !isCurrent || !analysis ? (
          <EmptyRanking title="Ready to find related papers" description="Run the analysis to search Semantic Scholar, OpenAlex and Crossref, then rank results by relevance." />
        ) : results.length ? (
          <div className="grid gap-3">
            <p className="mb-1 text-xs text-[#8997a6]">{results.length} papers ranked · scores combine semantic similarity, keyword overlap, recency and metadata quality.</p>
            {results.map((paper, index) => (
              <article key={paper.id} className="border-y border-[#e1e7ec] bg-white p-5">
                <div className="flex flex-wrap items-start gap-4">
                  <div className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-[#edf6f5] text-[#398798]">
                    {index === 0 ? <Trophy size={18} /> : <span className="text-sm font-extrabold">{index + 1}</span>}
                  </div>
                  <div className="min-w-0 flex-1">
                    <div className="flex flex-wrap items-start justify-between gap-3">
                      <div>
                        <h2 className="text-sm font-bold leading-relaxed text-[#173c5d]">{paper.title}</h2>
                        <p className="mt-1 text-xs text-[#8997a6]">
                          {paper.authors.slice(0, 4).join(", ") || "Authors unavailable"}
                          {paper.authors.length > 4 ? " et al." : ""}
                          {paper.year ? ` · ${paper.year}` : ""}
                          {paper.venue ? ` · ${paper.venue}` : ""}
                        </p>
                      </div>
                      <strong className="shrink-0 bg-[#edf6f5] px-3 py-1.5 text-sm text-[#398798]">
                        {Math.round(paper.relevance_score * 100)}%
                      </strong>
                    </div>
                    {paper.abstract ? <p className="mt-3 text-xs leading-relaxed text-[#65768a]">{paper.abstract}</p> : null}
                    <div className="mt-4 flex flex-wrap items-center gap-2">
                      {Object.entries(paper.score_breakdown).map(([key, value]) => (
                        <span key={key} className="bg-[#f3f6f7] px-2 py-1 text-[10px] text-[#718397]">
                          {key.replaceAll("_", " ")} {Math.round(value * 100)}%
                        </span>
                      ))}
                      {paper.matched_terms.map((term) => (
                        <span key={term} className="bg-[#eef3fb] px-2 py-1 text-[10px] text-[#5b7ca5]">{term}</span>
                      ))}
                      {(paper.url || paper.doi) ? (
                        <a
                          href={paper.url || `https://doi.org/${paper.doi}`}
                          target="_blank"
                          rel="noreferrer"
                          className="ml-auto inline-flex items-center gap-1 text-[10px] font-bold text-[#398798]"
                        >
                          View paper <ExternalLink size={12} />
                        </a>
                      ) : null}
                    </div>
                  </div>
                </div>
              </article>
            ))}
            {analysis.discovery.warnings.map((warning) => (
              <p key={warning} className="flex items-start gap-2 border border-[#f1e4c8] bg-[#fffcf4] p-3 text-xs text-[#8c7141]">
                <AlertCircle size={14} className="mt-0.5 shrink-0" />{warning}
              </p>
            ))}
          </div>
        ) : (
          <EmptyRanking title="No related papers returned" description={analysis.discovery.warnings.join(" ") || "The academic sources returned no suitable matches. Try again later."} />
        )}
      </div>
    </section>
  );
}

function EmptyRanking({ title, description }) {
  return (
    <div className="border-y border-[#e1e7ec] bg-white px-5 py-14 text-center">
      <Trophy size={28} className="mx-auto text-[#9aa7b6]" />
      <h2 className="mt-4 text-sm font-bold text-[#405369]">{title}</h2>
      <p className="mx-auto mt-2 max-w-lg text-xs leading-relaxed text-[#8997a6]">{description}</p>
    </div>
  );
}

export default PaperRanking;
