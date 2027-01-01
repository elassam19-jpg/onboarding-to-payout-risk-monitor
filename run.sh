#!/bin/bash
# Launches the Onboarding-to-Payout Risk Monitor with its theme.
cd "$(dirname "$0")"
[ -f ~/riskenv/bin/activate ] && source ~/riskenv/bin/activate
mkdir -p .streamlit
cat > .streamlit/config.toml <<'TOML'
[server]
headless = true

[browser]
gatherUsageStats = false

[client]
toolbarMode = "minimal"

[theme]
base = "dark"
primaryColor = "#4F8CFF"
backgroundColor = "#0B1020"
secondaryBackgroundColor = "#141C31"
textColor = "#E6EAF2"
font = "sans-serif"
baseRadius = "10px"
borderColor = "#1F2A44"
showWidgetBorder = true
dataframeBorderColor = "#1F2A44"
dataframeHeaderBackgroundColor = "#121A2E"
dataframeHeaderTextColor = "#8A94A6"
chartCategoricalColors = ["#4F8CFF", "#2FD4A1", "#FFB547", "#FF5C6C", "#A78BFA", "#22D3EE"]

[theme.sidebar]
backgroundColor = "#0E1428"
secondaryBackgroundColor = "#141C31"
borderColor = "#1F2A44"
TOML
echo "Open http://localhost:8501 in Chrome  (Ctrl+C here to stop)"
streamlit run app.py
