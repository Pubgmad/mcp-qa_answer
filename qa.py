#!/usr/bin/env python3

import asyncio
import json
import logging
from pathlib import Path
from typing import Any, Dict, List, Optional
import argparse
import sys
import os
import aiohttp
import hashlib
from datetime import datetime
import requests
from urllib.parse import quote

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

class ExternalAPIClient:
    
    def __init__(self):
        self.session = None
    
    async def __aenter__(self):
        self.session = aiohttp.ClientSession(headers={
            'User-Agent': 'MCP-Document-QA/1.0 (+https://example.com; support@example.com)',
            'Accept': 'application/json'
        })
        return self
    
    async def __aexit__(self, exc_type, exc_val, exc_tb):
        if self.session:
            await self.session.close()
    
    async def search_wikipedia(self, query: str) -> Dict:
        try:
            url = "https://en.wikipedia.org/api/rest_v1/page/summary/" + quote(query.replace(" ", "_"), safe="")
            async with self.session.get(url) as response:
                if response.status == 200:
                    data = await response.json()
                    return {
                        'title': data.get('title', ''),
                        'extract': data.get('extract', ''),
                        'url': data.get('content_urls', {}).get('desktop', {}).get('page', ''),
                        'source': 'Wikipedia'
                    }
                else:
                    return {'error': f'Wikipedia API returned status {response.status}'}
        except Exception as e:
            return {'error': f'Wikipedia search failed: {str(e)}'}
    
    async def fetch_web_content(self, url: str) -> Dict:
        try:
            async with self.session.get(url, timeout=10) as response:
                if response.status == 200:
                    content = await response.text()
                    return {
                        'url': url,
                        'content': content[:5000],
                        'status': response.status,
                        'content_type': response.headers.get('content-type', 'unknown')
                    }
                else:
                    return {'error': f'HTTP {response.status}', 'url': url}
        except Exception as e:
            return {'error': f'Failed to fetch {url}: {str(e)}'}
    
    async def call_openai_api(self, prompt: str) -> Dict:
        return {
            'response': f'Mock AI response to: {prompt}',
            'model': 'gpt-3.5-turbo',
            'source': 'OpenAI API (Mock)'
        }
    
    async def query_database(self, query: str) -> Dict:
        mock_data = {
            'users': [
                {'id': 1, 'name': 'Alice', 'role': 'admin'},
                {'id': 2, 'name': 'Bob', 'role': 'user'}
            ],
            'products': [
                {'id': 1, 'name': 'Laptop', 'price': 999},
                {'id': 2, 'name': 'Mouse', 'price': 25}
            ]
        }

        if 'user' in query.lower():
            return {'data': mock_data['users'], 'source': 'Database', 'table': 'users'}
        elif 'product' in query.lower():
            return {'data': mock_data['products'], 'source': 'Database', 'table': 'products'}
        else:
            return {'error': 'No matching data found', 'query': query}

class EnhancedDocumentStore:
    
    def __init__(self, docs_dir: str = "./documents"):
        self.docs_dir = Path(docs_dir)
        self.docs_dir.mkdir(exist_ok=True)
        self.documents = {}
        self.external_client = None
        self.load_documents()
    
    async def set_external_client(self, client: ExternalAPIClient):
        self.external_client = client
    
    def load_documents(self):
        for file_path in self.docs_dir.glob("*.txt"):
            try:
                with open(file_path, 'r', encoding='utf-8') as f:
                    content = f.read()
                    doc_id = file_path.stem
                    self.documents[doc_id] = {
                        'id': doc_id,
                        'title': file_path.stem.replace('_', ' ').title(),
                        'content': content,
                        'source': 'local',
                        'path': str(file_path),
                        'size': len(content),
                        'modified': datetime.fromtimestamp(file_path.stat().st_mtime).isoformat()
                    }
            except Exception as e:
                logging.error(f"Error loading {file_path}: {e}")
    
    async def search_with_external_sources(self, query: str) -> Dict:
        results = {
            'local_documents': self.search_local_documents(query),
            'external_sources': {}
        }
        
        if self.external_client:
            wiki_result = await self.external_client.search_wikipedia(query)
            results['external_sources']['wikipedia'] = wiki_result

            db_result = await self.external_client.query_database(query)
            results['external_sources']['database'] = db_result
        
        return results
    
    def search_local_documents(self, query: str) -> List[Dict]:
        query_lower = query.lower()
        results = []
        
        for doc_id, doc in self.documents.items():
            content_lower = doc['content'].lower()
            if query_lower in content_lower:
                occurrences = content_lower.count(query_lower)
                results.append({
                    **doc,
                    'matches': occurrences,
                    'preview': self._get_preview(doc['content'], query_lower)
                })
        
        results.sort(key=lambda x: x['matches'], reverse=True)
        return results
    
    def _get_preview(self, content: str, query: str, context_chars: int = 200) -> str:
        content_lower = content.lower()
        match_index = content_lower.find(query.lower())
        if match_index == -1:
            return content[:context_chars] + "..." if len(content) > context_chars else content
        
        start = max(0, match_index - context_chars // 2)
        end = min(len(content), match_index + len(query) + context_chars // 2)
        
        preview = content[start:end]
        if start > 0:
            preview = "..." + preview
        if end < len(content):
            preview = preview + "..."
            
        return preview

app = Server("enhanced-document-qa-server")
doc_store = EnhancedDocumentStore()
api_client = None

@app.list_resources()
async def list_resources() -> list[types.Resource]:
    resources = []
    for doc_id, doc in doc_store.documents.items():
        resources.append(types.Resource(
            uri=f"doc://{doc_id}",
            name=doc['title'],
            description=f"Local Document: {doc['title']} ({doc['size']} chars)",
            mimeType="text/plain"
        ))
    
    resources.extend([
        types.Resource(
            uri="external://wikipedia",
            name="Wikipedia Search",
            description="Search Wikipedia for information",
            mimeType="application/json"
        ),
        types.Resource(
            uri="external://database",
            name="Database Query",
            description="Query internal database",
            mimeType="application/json"
        )
    ])
    
    return resources

@app.read_resource()
async def read_resource(uri: str) -> str:
    if uri.startswith("doc://"):
        doc_id = uri[6:]
        doc = doc_store.documents.get(doc_id)
        if not doc:
            raise ValueError(f"Document not found: {doc_id}")
        return doc['content']
    
    elif uri.startswith("external://"):
        resource_type = uri[11:]
        return f"External resource: {resource_type}. Use tools to interact with this resource."
    
    else:
        raise ValueError(f"Unsupported URI scheme: {uri}")

@app.list_tools()
async def list_tools() -> list[types.Tool]:
    return [
        types.Tool(
            name="search_documents",
            description="Search local documents for keywords",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query"}
                },
                "required": ["query"]
            }
        ),
        
        types.Tool(
            name="search_wikipedia",
            description="Search Wikipedia using external API",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Wikipedia search term"}
                },
                "required": ["query"]
            }
        ),
        
        types.Tool(
            name="fetch_web_content",
            description="Fetch content from any web URL",
            inputSchema={
                "type": "object",
                "properties": {
                    "url": {"type": "string", "description": "URL to fetch content from"}
                },
                "required": ["url"]
            }
        ),
        
        types.Tool(
            name="query_database",
            description="Query internal database for information",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Database query description"}
                },
                "required": ["query"]
            }
        ),
        
        types.Tool(
            name="hybrid_search",
            description="Search both local documents and external sources simultaneously",
            inputSchema={
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query for multiple sources"}
                },
                "required": ["query"]
            }
        ),
        
        types.Tool(
            name="call_ai_api",
            description="Call external AI API for additional processing",
            inputSchema={
                "type": "object",
                "properties": {
                    "prompt": {"type": "string", "description": "Prompt to send to external AI"}
                },
                "required": ["prompt"]
            }
        )
    ]

@app.call_tool()
async def call_tool(name: str, arguments: dict) -> list[types.TextContent]:
    
    if name == "search_documents":
        query = arguments.get("query", "")
        results = doc_store.search_local_documents(query)
        
        if not results:
            return [types.TextContent(type="text", text=f"No local documents found for: '{query}'")]
        
        response = f"Found {len(results)} local document(s):\n\n"
        for result in results[:3]:
            response += f"**{result['title']}**\n{result['preview']}\n\n"
        
        return [types.TextContent(type="text", text=response)]
    
    elif name == "search_wikipedia":
        query = arguments.get("query", "")
        if not query:
            return [types.TextContent(type="text", text="Please provide a search query.")]
        
        if api_client:
            result = await api_client.search_wikipedia(query)
            if 'error' in result:
                response = f"Wikipedia search error: {result['error']}"
            else:
                response = f"**Wikipedia: {result['title']}**\n\n"
                response += f"{result['extract']}\n\n"
                response += f"Source: {result['url']}"
        else:
            response = "External API client not available."
        
        return [types.TextContent(type="text", text=response)]
    
    elif name == "fetch_web_content":
        url = arguments.get("url", "")
        if not url:
            return [types.TextContent(type="text", text="Please provide a URL.")]
        
        if api_client:
            result = await api_client.fetch_web_content(url)
            if 'error' in result:
                response = f"Failed to fetch {url}: {result['error']}"
            else:
                response = f"**Content from {url}**\n\n"
                response += f"Status: {result['status']}\n"
                response += f"Content Type: {result['content_type']}\n\n"
                response += f"Content Preview:\n{result['content'][:1000]}..."
        else:
            response = "External API client not available."
        
        return [types.TextContent(type="text", text=response)]
    
    elif name == "query_database":
        query = arguments.get("query", "")
        if not query:
            return [types.TextContent(type="text", text="Please provide a database query.")]
        
        if api_client:
            result = await api_client.query_database(query)
            if 'error' in result:
                response = f"Database query error: {result['error']}"
            else:
                response = f"**Database Results ({result.get('table', 'unknown')})**\n\n"
                response += json.dumps(result['data'], indent=2)
        else:
            response = "External API client not available."
        
        return [types.TextContent(type="text", text=response)]
    
    elif name == "hybrid_search":
        query = arguments.get("query", "")
        if not query:
            return [types.TextContent(type="text", text="Please provide a search query.")]
        
        if api_client:
            results = await doc_store.search_with_external_sources(query)
            
            response = f"**Hybrid Search Results for '{query}'**\n\n"
            
            local_results = results['local_documents']
            if local_results:
                response += f"**Local Documents ({len(local_results)} found):**\n"
                for result in local_results[:2]:
                    response += f"• {result['title']}: {result['preview'][:200]}...\n\n"
            
            external_results = results['external_sources']
            if external_results.get('wikipedia') and 'extract' in external_results['wikipedia']:
                wiki = external_results['wikipedia']
                response += f"**Wikipedia:**\n• {wiki['title']}: {wiki['extract'][:200]}...\n\n"
            
            if external_results.get('database') and 'data' in external_results['database']:
                db = external_results['database']
                response += f"**Database:**\n• Found {len(db['data'])} records in {db.get('table', 'unknown')}\n\n"
        
        else:
            response = "External API client not available for hybrid search."
        
        return [types.TextContent(type="text", text=response)]
    
    elif name == "call_ai_api":
        prompt = arguments.get("prompt", "")
        if not prompt:
            return [types.TextContent(type="text", text="Please provide a prompt.")]
        
        if api_client:
            result = await api_client.call_openai_api(prompt)
            response = f"**AI API Response:**\n\n{result['response']}\n\n"
            response += f"Model: {result['model']}\nSource: {result['source']}"
        else:
            response = "External AI API client not available."
        
        return [types.TextContent(type="text", text=response)]
    
    else:
        return [types.TextContent(type="text", text=f"Unknown tool: {name}")]

def create_sample_documents():
    sample_docs = {
        "ai_overview": """
Artificial Intelligence Overview

AI is transforming industries through machine learning, natural language processing, and computer vision.
Key applications include autonomous vehicles, medical diagnosis, and intelligent assistants.
        """,
        
        "api_integration": """
API Integration Best Practices

Modern applications rely on external APIs for data enrichment, third-party services, and microservice communication.
Important considerations include rate limiting, error handling, and data validation.
        """
    }
    
    docs_dir = Path("./documents")
    docs_dir.mkdir(exist_ok=True)
    
    for doc_id, content in sample_docs.items():
        file_path = docs_dir / f"{doc_id}.txt"
        if not file_path.exists():
            with open(file_path, 'w', encoding='utf-8') as f:
                f.write(content.strip())

async def main():
    global api_client
    
    parser = argparse.ArgumentParser(description="Enhanced MCP Document Q&A Server")
    parser.add_argument(
        "--stdio",
        action="store_true",
        help="Run as MCP stdio server (intended to be launched by an MCP client)",
    )
    parser.add_argument(
        "--demo",
        metavar="QUERY",
        help="Run a one-off hybrid search demo and exit",
    )
    args = parser.parse_args()

    create_sample_documents()
    logging.basicConfig(level=logging.INFO)

    api_client = ExternalAPIClient()
    await doc_store.set_external_client(api_client)

    async with api_client:
        should_run_stdio = args.stdio or (not sys.stdin.isatty())

        if should_run_stdio:
            if args.stdio and sys.stdin.isatty() and sys.stdout.isatty():
                logging.error(
                    "--stdio mode requires being launched by an MCP client (non-TTY stdin/stdout). "
                    "Run without --stdio for guidance, or let your MCP client launch this server."
                )
                return
            async with stdio_server() as streams:
                logging.info("Enhanced MCP server starting with external API integration...")
                await app.run(streams[0], streams[1])
            return

        if args.demo:
            results = await doc_store.search_with_external_sources(args.demo)
            print(json.dumps(results, indent=2))
            return

        logging.info(
            "Interactive run detected. To start the MCP stdio server, pass --stdio (typically the client launches this). "
            "For a quick test without a client, use --demo 'your query'."
        )
        return

if __name__ == "__main__":
    try:
        asyncio.run(main())
    except KeyboardInterrupt:
        logging.info("Server stopped by user")
    except Exception as e:
        logging.error(f"Server error: {e}")
        sys.exit(1)