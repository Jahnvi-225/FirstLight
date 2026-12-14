"""Deterministic hypothesis template library.

Templates describe interpretations under test - never facts. Selection is
deterministic: a template is investigable only when the project's configured
evidence sources and metric capabilities make it testable. ShopPulse-specific
templates (fault injection) are gated to the shoppulse profile / mapped
capabilities so generic projects never see them.
"""
