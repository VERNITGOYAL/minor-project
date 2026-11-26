import { apiFetch } from "./apiClient";

const ACCESS_TOKEN_KEY = "researchai-access-token";

export async function analyzeResearch(paperIds) {
  const token = localStorage.getItem(ACCESS_TOKEN_KEY);
  const response = await apiFetch("/api/research/analyze", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      ...(token ? { Authorization: `Bearer ${token}` } : {}),
    },
    body: JSON.stringify({ paper_ids: paperIds }),
  });
  const data = await response.json();

  if (!response.ok) {
    if (response.status === 401) {
      localStorage.removeItem(ACCESS_TOKEN_KEY);
      localStorage.removeItem("researchai-session");
      window.dispatchEvent(new CustomEvent("researchai:auth-expired"));
    }
    throw new Error(data.detail || "Unable to analyze your research papers.");
  }

  return data;
}
