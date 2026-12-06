"""Online LLM-as-Judge adapter using Vertex AI Gen AI Evaluation Service (pinned to EU)."""

from __future__ import annotations

from typing import Any


def run_vertex_genai_judge(
    project_id: str,
    eval_rows: list[dict[str, str]],
    location: str = "europe-west4",
    experiment_name: str = "supplier-risk-groundedness-eval",
) -> dict[str, Any]:  # pragma: no cover - requires live GCP Vertex AI
    """Evaluate rationale groundedness & coherence with Vertex AI Gen AI Evaluation Service.

    Each row in `eval_rows` should contain:
        {"context": "<retrieved evidence>", "prompt": "<control requirement>", "response": "<verdict + rationale>"}
    """
    if not location.startswith("europe-"):
        raise ValueError(f"EU residency violation: Vertex AI Eval location must be europe-*, got '{location}'.")

    import pandas as pd  # type: ignore[import-not-found]
    import vertexai  # type: ignore[import-not-found]
    from vertexai.evaluation import EvalTask, MetricPromptTemplateExamples  # type: ignore[import-not-found]

    vertexai.init(project=project_id, location=location)
    eval_df = pd.DataFrame(eval_rows)

    task = EvalTask(
        dataset=eval_df,
        metrics=[
            MetricPromptTemplateExamples.Pointwise.GROUNDEDNESS,
            MetricPromptTemplateExamples.Pointwise.COHERENCE,
        ],
        experiment=experiment_name,
    )
    result = task.evaluate()
    return dict(result.summary_metrics)
