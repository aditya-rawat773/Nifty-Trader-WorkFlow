# Research agent design

The ordered workflow runs Research Director → Strategy Scientist → S/R Analyst → Rules Engineer → Data Auditor → Options Intelligence → Backtesting and Validation → Independent Red Team → Research Director.

Each role receives a typed, capability-filtered evidence envelope. The strategy scientist can read the hypothesis and configuration. The rules and S/R specialists can read configuration. Data and options specialists read coverage, and validation reads the evaluation summaries. The red team has configuration, coverage and results. Only the director can read every evidence category. Each step emits a typed finding in the experiment record.

The default roles run in-process with deterministic findings. A typed advisory provider can supply model-generated text through the Python API and receives only the role's serialized evidence. No model service is configured or invoked by the CLI. A provider is trusted code at the integration boundary and should isolate its own model runtime. Advisory text cannot edit stored metrics or authorize orders. The red-team checks run independently of advisory text and check chronology, duplicate orders, same-session exits, net target outcomes and unresolved positions. The current study always withholds promotion because a fresh holdout has not been established.
