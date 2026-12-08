"""LLM provider abstraction for OpsPilot agent reasoning stages.

The LLM NEVER touches infrastructure: it only sees summarized evidence and
returns structured JSON validated by Pydantic. All operational data still
flows exclusively through the MCP executor.
"""
