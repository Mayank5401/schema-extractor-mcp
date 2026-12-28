---
title: Schema Extractor
emoji: 🧩
colorFrom: indigo
colorTo: purple
sdk: docker
app_port: 7860
pinned: false
license: mit
short_description: Web page to validated JSON, with a self-repairing LLM agent
---

# Schema Extractor (public demo)

Paste a public web page, pick what to extract, and get JSON validated by Pydantic. If the
model's answer is empty or invalid, the agent reads the page again and repairs it.

This demo runs on Gemini, reads only a few sample sites, and limits runs per visit and
per day. Run it yourself, with a free local model and any public page, from the
[source repository](https://github.com/Mayank5401/schema-extractor-mcp).
