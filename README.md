Workflow example

AI: "Search Wikipedia for Python"
    ↓
MCP Server: calls search_wikipedia()
    ↓  
ExternalAPIClient: HTTP GET to Wikipedia
    ↓
Wikipedia API: returns JSON data
    ↓
Back to AI: "Here's what Wikipedia says about Python..."


run:
Interactive guidance: python qa.py
Demo hybrid search: python qa.py --demo "artificial intelligence"
Stdio server (client-managed): (launched by client) python qa.py --stdio

