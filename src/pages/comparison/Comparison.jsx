import { useState } from "react";
import {
  AlertCircle,
  Check,
  FileText,
  GitCompare,
  LoaderCircle,
  Plus,
  RefreshCw,
} from "lucide-react";
import { analyzePaper } from "../../services/paperService";
import { usePaperStore } from "../../store/paperStore";
import { formatDisplayValue } from "../../utils/formatDisplayValue";

const comparisonFields = [
  { key: "summary", label: "Summary" },
  { key: "objective", label: "Research objective" },
  { key: "problem", label: "Problem addressed" },
  { key: "models", label: "Models and algorithms" },
  { key: "methodology", label: "Methodology" },
  { key: "dataset", label: "Dataset" },
  { key: "data_source", label: "Data source" },
  { key: "accuracy", label: "Accuracy" },
  { key: "other_metrics", label: "Other evaluation metrics" },
  { key: "findings", label: "Key findings" },
  { key: "limitations", label: "Limitations" },
  { key: "keywords", label: "Keywords" },
];

function Comparison() {
  const { papers } = usePaperStore();
  const [selected, setSelected] = useState([]);
  const [analyses, setAnalyses] = useState({});
  const [comparedIds, setComparedIds] = useState([]);
  const [loading, setLoading] = useState(false);

  const selectedIds = selected.map((paper) => paper.id);
  const hasCurrentComparison = selectedIds.length === comparedIds.length
    && selectedIds.every((id, index) => id === comparedIds[index]);

  function toggle(paper) {
    setSelected((current) => {
      const alreadySelected = current.some((item) => item.id === paper.id);
      if (alreadySelected) {
        return current.filter((item) => item.id !== paper.id);
      }
      if (current.length >= 4) {
        return current;
      }
      return [...current, paper];
    });
  }

  async function compareSelected() {
    setLoading(true);
    const results = [];
    for (const paper of selected) {
      try {
        const result = await analyzePaper(paper.id);
        results.push([paper.id, { status: "ready", ...result }]);
      } catch (error) {
        results.push([
          paper.id,
          {
            status: "error",
            error: error instanceof Error ? error.message : "Unable to analyze this paper.",
          },
        ]);
      }
    }
    setAnalyses(Object.fromEntries(results));
    setComparedIds(selected.map((paper) => paper.id));
    setLoading(false);
  }

  const currentAnalyses = hasCurrentComparison
    ? analyses
    : {};

  return (
    <section className="px-4 pb-10 sm:px-8 lg:px-10">
      <div className="py-8 sm:py-10">
        <div className="mb-7 flex items-end justify-between gap-4">
          <div>
            <p className="text-[10px] font-extrabold tracking-[1.4px] text-[#64a9b0]">
              COMPARE EVIDENCE
            </p>
            <h1 className="mt-2 text-3xl font-bold text-[#173c5d]">
              Paper comparison
            </h1>
            <p className="mt-2 text-sm text-[#788598]">
              Compare models, evaluation metrics, findings, and limitations using evidence from each paper.
            </p>
          </div>
          <GitCompare className="shrink-0 text-[#398798]" size={30} />
        </div>

        <section className="border-y border-[#e1e7ec] bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e8edf0] px-5 py-4">
            <div>
              <h2 className="text-sm font-bold text-[#405369]">Select papers</h2>
              <p className="mt-1 text-[11px] text-[#8997a6]">
                Choose 2–4 papers. Each paper is analyzed with citations to its source pages.
              </p>
            </div>
            <span className="text-xs font-bold text-[#398798]">
              {selected.length} selected
            </span>
          </div>

          {papers.length === 0 ? (
            <div className="px-5 py-12 text-center">
              <FileText size={25} className="mx-auto text-[#9aa7b6]" />
              <p className="mt-3 text-sm font-bold text-[#536477]">No papers available</p>
              <p className="mt-1 text-xs text-[#8997a6]">Upload papers before comparing them.</p>
            </div>
          ) : (
            <div className="grid gap-2 p-5 sm:grid-cols-2">
              {papers.map((paper) => {
                const isSelected = selected.some((item) => item.id === paper.id);
                const limitReached = selected.length >= 4 && !isSelected;
                return (
                  <button
                    key={paper.id}
                    type="button"
                    onClick={() => toggle(paper)}
                    disabled={limitReached}
                    aria-pressed={isSelected}
                    className={`flex items-center gap-3 border px-3 py-3 text-left text-xs font-semibold disabled:cursor-not-allowed disabled:opacity-50 ${
                      isSelected
                        ? "border-[#8bc5cd] bg-[#edf7f8] text-[#236e86]"
                        : "border-[#e1e7ec] text-[#718397]"
                    }`}
                  >
                    <span className={`grid h-6 w-6 shrink-0 place-items-center border ${isSelected ? "border-[#398798] bg-[#398798] text-white" : "border-[#cbd6dc]"}`}>
                      {isSelected ? <Check size={14} /> : <Plus size={14} />}
                    </span>
                    <FileText size={16} className="shrink-0" />
                    <span className="truncate">{paper.title || paper.name || "Untitled paper"}</span>
                  </button>
                );
              })}
            </div>
          )}
        </section>

        <section className="mt-6 overflow-x-auto border-y border-[#e1e7ec] bg-white">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#e8edf0] px-5 py-4">
            <div className="flex items-center gap-3">
              <GitCompare size={17} className="text-[#398798]" />
              <div>
                <h2 className="text-sm font-bold text-[#405369]">Detailed comparison</h2>
                <p className="mt-1 text-[10px] text-[#8997a6]">
                  Missing details are marked as not specified; analysis does not infer absent results.
                </p>
              </div>
            </div>
            <button
              type="button"
              onClick={compareSelected}
              disabled={selected.length < 2 || loading}
              className="inline-flex items-center gap-2 bg-[#173c5d] px-4 py-2.5 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
            >
              {loading ? <LoaderCircle size={14} className="animate-spin" /> : <RefreshCw size={14} />}
              {loading ? "Analyzing papers..." : hasCurrentComparison ? "Refresh comparison" : "Analyze comparison"}
            </button>
          </div>

          {selected.length < 2 ? (
            <EmptyComparison
              title="Select at least 2 papers"
              description="Choose two to four papers above to compare their methods, models, accuracy, metrics, findings, and limitations."
            />
          ) : !hasCurrentComparison ? (
            <EmptyComparison
              title="Ready to compare"
              description="Analyze the selected papers to build a detailed side-by-side comparison from their contents."
            />
          ) : (
            <ComparisonTable papers={selected} analyses={currentAnalyses} />
          )}
        </section>
      </div>
    </section>
  );
}

function ComparisonTable({ papers, analyses }) {
  return (
    <table className="w-full min-w-[1100px] table-fixed text-left text-xs">
      <thead>
        <tr className="border-b border-[#e8edf0]">
          <th className="sticky left-0 z-10 w-48 bg-white px-5 py-4 text-[#536477]">Dimension</th>
          {papers.map((paper) => {
            const result = analyses[paper.id];
            const analyzedAuthors = formatDisplayValue(result?.analysis?.authors);
            return (
              <th className="min-w-[220px] px-4 py-4 align-top text-[#536477]" key={paper.id}>
                <span className="block leading-relaxed">{paper.title || paper.name}</span>
                <span className="mt-1 block text-[10px] font-normal text-[#8997a6]">
                  {analyzedAuthors || paper.author || "Author not specified"}
                  {paper.year ? ` · ${paper.year}` : ""}
                </span>
                {result?.status === "error" ? (
                  <span className="mt-2 block text-[10px] font-semibold leading-relaxed text-[#b34f4f]">
                    <AlertCircle size={12} className="mr-1 inline" />{result.error}
                  </span>
                ) : result?.status === "ready" ? (
                  <span className="mt-2 inline-flex items-center gap-1 text-[10px] font-semibold text-[#2b8d81]">
                    <Check size={12} /> Analyzed
                  </span>
                ) : null}
              </th>
            );
          })}
        </tr>
      </thead>
      <tbody>
        {comparisonFields.map(({ key, label }) => (
          <tr className="border-b border-[#edf0f3] align-top" key={key}>
            <th className="sticky left-0 z-10 bg-white px-5 py-4 font-bold text-[#398798]">{label}</th>
            {papers.map((paper) => (
              <td className="px-4 py-4" key={paper.id}>
                <ComparisonValue result={analyses[paper.id]} field={key} />
              </td>
            ))}
          </tr>
        ))}
        <tr className="align-top">
          <th className="sticky left-0 z-10 bg-white px-5 py-4 font-bold text-[#398798]">Evidence excerpts</th>
          {papers.map((paper) => (
            <td className="px-4 py-4" key={paper.id}>
              <EvidenceSources result={analyses[paper.id]} />
            </td>
          ))}
        </tr>
      </tbody>
    </table>
  );
}

function ComparisonValue({ result, field }) {
  if (result?.status === "error") {
    return <p className="text-xs text-[#9aa7b6]">Unavailable because this paper could not be analyzed.</p>;
  }
  if (result?.status !== "ready") {
    return <p className="text-xs text-[#8997a6]">Not analyzed.</p>;
  }

  const value = result.analysis?.[field];
  const list = Array.isArray(value) ? value : null;
  const display = formatDisplayValue(value);
  if (!display) {
    return <p className="text-xs italic text-[#9aa7b6]">Not specified in the paper.</p>;
  }
  if (list) {
    return (
      <ul className="grid gap-2">
        {list.map((item, index) => (
          <li key={`${index}-${formatDisplayValue(item).slice(0, 40)}`} className="border-l-2 border-[#64a9b0] pl-3 leading-relaxed text-[#536477]">
            {formatDisplayValue(item)}
          </li>
        ))}
      </ul>
    );
  }
  return <p className="whitespace-pre-wrap leading-relaxed text-[#536477]">{display}</p>;
}

function EvidenceSources({ result }) {
  if (result?.status === "error") {
    return <p className="text-xs text-[#a54c53]">Evidence unavailable because this paper could not be analyzed.</p>;
  }
  if (result?.status !== "ready" || !result.sources?.length) {
    return <p className="text-xs text-[#9aa7b6]">No source excerpts returned.</p>;
  }
  return (
    <ul className="grid gap-3">
      {result.sources.map((source, index) => (
        <li key={`${source.paper_id}-${source.page}-${index}`} className="border-l-2 border-[#64a9b0] pl-3">
          <p className="font-semibold text-[#536477]">{source.title}, page {source.page}</p>
          <p className="mt-1 leading-relaxed text-[#718397]">{source.snippet}</p>
        </li>
      ))}
    </ul>
  );
}

function EmptyComparison({ title, description }) {
  return (
    <div className="px-5 py-14 text-center">
      <GitCompare size={25} className="mx-auto text-[#9aa7b6]" />
      <p className="mt-3 text-sm font-bold text-[#536477]">{title}</p>
      <p className="mt-1 text-xs text-[#8997a6]">{description}</p>
    </div>
  );
}

export default Comparison;
