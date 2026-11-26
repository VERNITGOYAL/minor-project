import { useSyncExternalStore } from "react";
import { analyzeResearch } from "../services/researchService";

let state = {
  analysis: null,
  paperIds: [],
  gapPaperIds: [],
  graphPaperIds: [],
  rankPaperIds: [],
  loading: false,
  error: null,
};

const listeners = new Set();

function emit() {
  listeners.forEach((listener) => listener());
}

function setState(nextState) {
  state = { ...state, ...nextState };
  emit();
}

export function setGapPaperIds(paperIds) {
  setState({ gapPaperIds: paperIds });
}

export function setGraphPaperIds(paperIds) {
  setState({ graphPaperIds: paperIds });
}

export function setRankPaperIds(paperIds) {
  setState({ rankPaperIds: paperIds });
}

export async function runResearchAnalysis(paperIds) {
  setState({ loading: true, error: null });
  try {
    const analysis = await analyzeResearch(paperIds);
    setState({ analysis, paperIds: [...paperIds], loading: false });
    return analysis;
  } catch (error) {
    setState({
      loading: false,
      error: error instanceof Error ? error.message : "Research analysis failed.",
    });
    throw error;
  }
}

export function useResearchStore() {
  return useSyncExternalStore(
    (listener) => {
      listeners.add(listener);
      return () => listeners.delete(listener);
    },
    () => state,
    () => state
  );
}
