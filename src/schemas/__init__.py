"""Data contracts: the shape of every piece of data that moves through the system.

Every class in this package is a Pydantic model. Pydantic checks the type of each
field when an object is built and turns objects into JSON and back, which is how the
agents hand results to each other (ADR-0001). This package holds shapes only, no
business logic.
"""
