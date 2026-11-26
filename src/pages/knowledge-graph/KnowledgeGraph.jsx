import { useMemo, useState } from "react";
import { AlertCircle, LoaderCircle, Network, Sparkles } from "lucide-react";
import PaperSelection from "../../components/research/PaperSelection";
import {
  runResearchAnalysis,
  setGraphPaperIds,
  useResearchStore,
} from "../../store/researchStore";
import { usePaperStore } from "../../store/paperStore";

const colors = {
  paper: "#173c5d",
  author: "#5b7ca5",
  concept: "#398798",
  method: "#7272ad",
  dataset: "#d29356",
  algorithm: "#5e9d7c",
  gap: "#c56c76",
};

function KnowledgeGraph() {
  const { papers } = usePaperStore();
  const { analysis, paperIds, graphPaperIds, loading, error } = useResearchStore();
  const [selectedId, setSelectedId] = useState(null);
  const currentIds = useMemo(() => papers.map((paper) => paper.id), [papers]);
  const availableIds = new Set(currentIds);
  const selectedIds = graphPaperIds.filter((id) => availableIds.has(id));
  const isCurrent = selectedIds.length >= 2
    && selectedIds.length === paperIds.length
    && selectedIds.every((id, index) => id === paperIds[index]);
  const graph = isCurrent ? analysis?.graph : null;
  const nodes = graph?.nodes.slice(0, 40) || [];
  const positions = nodes.map((node, index) => {
    const angle = (2 * Math.PI * index) / Math.max(nodes.length, 1) - Math.PI / 2;
    const radius = nodes.length > 1 ? 180 : 0;
    return {
      ...node,
      x: 450 + Math.cos(angle) * radius,
      y: 255 + Math.sin(angle) * radius,
    };
  });
  const positionById = new Map(positions.map((node) => [node.id, node]));
  const graphNodeById = new Map((graph?.nodes || []).map((node) => [node.id, node]));
  const edges = (graph?.edges || []).filter(
    (edge) => positionById.has(edge.source) && positionById.has(edge.target)
  );
  const selectedNode = positions.find((node) => node.id === selectedId);
  const selectedConnections = selectedNode
    ? (graph?.edges || [])
      .filter((edge) => edge.source === selectedNode.id || edge.target === selectedNode.id)
      .map((edge) => ({
        edge,
        node: graphNodeById.get(edge.source === selectedNode.id ? edge.target : edge.source),
      }))
      .filter((connection) => connection.node)
    : [];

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
            <p className="text-[10px] font-extrabold tracking-[1.4px] text-[#64a9b0]">CONNECT THE EVIDENCE</p>
            <h1 className="mt-2 text-3xl font-bold text-[#173c5d]">Knowledge graph</h1>
            <p className="mt-2 text-sm text-[#788598]">Explore concepts, methods, authors and research gaps across your literature.</p>
          </div>
          <button
            type="button"
            onClick={analyze}
            disabled={selectedIds.length < 2 || loading}
            className="inline-flex items-center gap-2 bg-[#173c5d] px-4 py-3 text-xs font-bold text-white disabled:cursor-not-allowed disabled:opacity-50"
          >
            {loading ? <LoaderCircle size={15} className="animate-spin" /> : <Sparkles size={15} />}
            {loading ? "Building graph..." : graph ? "Refresh graph" : "Generate selected graph"}
          </button>
        </div>

        <PaperSelection
          papers={papers}
          selectedIds={selectedIds}
          onChange={setGraphPaperIds}
          minimumSelection={2}
        />

        {error ? <div role="alert" className="mb-5 flex gap-2 border border-[#f1d2c8] bg-[#fff8f5] p-3 text-xs text-[#9b5948]"><AlertCircle size={15} />{error}</div> : null}
        {!papers.length ? (
          <EmptyGraph title="No research data available" description="Upload papers first, then generate a graph of their concepts and relationships." />
        ) : selectedIds.length < 2 ? (
          <EmptyGraph
            title={selectedIds.length === 1 ? "Select one more paper" : "Choose at least 2 papers"}
            description="Select at least two papers to build a graph of relationships across studies."
          />
        ) : !graph ? (
          <EmptyGraph title="Your graph is ready to generate" description="Run the research analysis to extract concepts, authors, methods, datasets and supported gaps." />
        ) : (
          <div className="grid gap-5 lg:grid-cols-[1fr_260px]">
            <section className="relative min-h-[510px] overflow-hidden border-y border-[#dfe7eb] bg-white">
              <svg className="absolute inset-0 h-full w-full" viewBox="0 0 900 510" role="img" aria-label="Interactive research knowledge graph">
                {edges.map((edge) => {
                  const source = positionById.get(edge.source);
                  const target = positionById.get(edge.target);
                  return (
                    <line
                      key={edge.id}
                      x1={source.x}
                      y1={source.y}
                      x2={target.x}
                      y2={target.y}
                      stroke="#cbd8df"
                      strokeWidth={Math.max(1, Math.min(3, edge.weight || 1))}
                    />
                  );
                })}
                {positions.map((node) => (
                  <g
                    key={node.id}
                    role="button"
                    tabIndex={0}
                    aria-label={`${node.type}: ${node.label}`}
                    onClick={() => setSelectedId(node.id)}
                    onKeyDown={(event) => {
                      if (event.key === "Enter" || event.key === " ") setSelectedId(node.id);
                    }}
                    className="cursor-pointer"
                  >
                    <circle cx={node.x} cy={node.y} r="25" fill={colors[node.type] || "#718397"} opacity={selectedId === node.id ? 1 : 0.88} />
                    <text x={node.x} y={node.y + 39} textAnchor="middle" fill="#536477" fontSize="11">{node.label.slice(0, 22)}</text>
                  </g>
                ))}
              </svg>
              <div className="absolute bottom-3 left-3 flex flex-wrap gap-2 bg-white/90 p-2 text-[10px] text-[#536477]">
                {Object.entries(colors).map(([type, color]) => (
                  <span key={type} className="inline-flex items-center gap-1">
                    <span className="h-2 w-2 rounded-full" style={{ backgroundColor: color }} />
                    {type}
                  </span>
                ))}
              </div>
              {nodes.length < graph.nodes.length ? (
                <p className="absolute right-3 top-3 bg-white/90 px-2 py-1 text-[10px] text-[#8997a6]">
                  Showing 40 of {graph.nodes.length} nodes
                </p>
              ) : null}
            </section>

            <aside className="border-y border-[#e1e7ec] bg-white p-5">
              <Network size={22} className="text-[#398798]" />
              <h2 className="mt-3 text-lg font-bold text-[#173c5d]">{selectedNode?.label || "Research network"}</h2>
              <p className="mt-2 text-xs leading-relaxed text-[#8997a6]">
                {selectedNode
                  ? `${selectedNode.type} · ${selectedNode.grounded ? "grounded in the analyzed literature" : "inferred"}`
                  : "Select a node to inspect its type and supporting information."}
              </p>
              {selectedNode ? (
                <>
                  {Object.keys(selectedNode.properties).length ? (
                    <dl className="mt-5 grid gap-3 border-t border-[#e8edf0] pt-4">
                      {Object.entries(selectedNode.properties).map(([key, value]) => (
                        <div key={key}>
                          <dt className="text-[10px] font-bold uppercase tracking-wide text-[#9aa7b6]">
                            {key.replaceAll("_", " ")}
                          </dt>
                          <dd className="mt-1 break-words text-xs leading-relaxed text-[#536477]">
                            {Array.isArray(value) ? value.join(", ") : typeof value === "object" && value !== null ? JSON.stringify(value) : String(value)}
                          </dd>
                        </div>
                      ))}
                    </dl>
                  ) : null}
                  <div className="mt-5 border-t border-[#e8edf0] pt-4">
                    <h3 className="text-[10px] font-bold uppercase tracking-wide text-[#9aa7b6]">
                      Connections ({selectedConnections.length})
                    </h3>
                    {selectedConnections.length ? (
                      <ul className="mt-2 grid gap-2">
                        {selectedConnections.map(({ edge, node }) => (
                          <li key={edge.id} className="text-xs leading-relaxed text-[#536477]">
                            <span className="font-semibold text-[#398798]">{edge.type.replaceAll("_", " ")}</span>
                            <span className="block">{node.label}</span>
                          </li>
                        ))}
                      </ul>
                    ) : (
                      <p className="mt-2 text-xs text-[#8997a6]">No connected nodes.</p>
                    )}
                  </div>
                </>
              ) : null}
              <div className="mt-6 grid gap-3 border-t border-[#e8edf0] pt-4 text-xs text-[#536477]">
                <span>{graph.nodes.length} nodes</span>
                <span>{graph.edges.length} relationships</span>
                <span>{(graph.stats.by_type || {}).paper || 0} paper nodes</span>
              </div>
              {graph.warnings.length ? <p className="mt-5 text-[10px] leading-relaxed text-[#9b5948]">{graph.warnings.join(" ")}</p> : null}
            </aside>
          </div>
        )}
      </div>
    </section>
  );
}

function EmptyGraph({ title, description }) {
  return (
    <div className="flex min-h-[420px] items-center justify-center border-y border-[#dfe7eb] bg-white px-5 text-center">
      <div>
        <div className="mx-auto grid h-14 w-14 place-items-center rounded-full bg-[#e8f4f7] text-[#398798]"><Network size={25} /></div>
        <h2 className="mt-4 text-sm font-bold text-[#405369]">{title}</h2>
        <p className="mx-auto mt-2 max-w-md text-xs leading-relaxed text-[#8997a6]">{description}</p>
      </div>
    </div>
  );
}

export default KnowledgeGraph;
