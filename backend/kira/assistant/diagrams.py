"""Canonical process graphs and host-owned diagram versions."""

from typing import Annotated, Literal
from uuid import UUID

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from kira.assistant.sources import DiagramSource

Label = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
NodeId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=48)]


class DiagramNode(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: NodeId
    kind: Literal["step", "decision"]
    label: Label


class DiagramEdge(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source: NodeId = Field(alias="from")
    to: NodeId
    label: (
        Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
        | None
    ) = None


class DiagramGraph(BaseModel):
    model_config = ConfigDict(extra="forbid")
    title: Label
    nodes: list[DiagramNode] = Field(min_length=1, max_length=40)
    edges: list[DiagramEdge] = Field(max_length=80)

    @model_validator(mode="after")
    def validate_edges(self) -> "DiagramGraph":
        kinds = {node.id: node.kind for node in self.nodes}
        if len(kinds) != len(self.nodes):
            raise ValueError("nodes: each id must be unique")
        outgoing: dict[str, list[DiagramEdge]] = {node_id: [] for node_id in kinds}
        adjacent: dict[str, set[str]] = {node_id: set() for node_id in kinds}
        for index, edge in enumerate(self.edges):
            if edge.source not in kinds or edge.to not in kinds:
                raise ValueError(f"edges[{index}]: both endpoints must match node ids")
            outgoing[edge.source].append(edge)
            adjacent[edge.source].add(edge.to)
            adjacent[edge.to].add(edge.source)
        for node_id, branches in outgoing.items():
            if kinds[node_id] == "decision" and len(self.nodes) > 1 and len(branches) < 2:
                raise ValueError("edges: a decision needs two outgoing paths")
            if (
                len(branches) > 1
                and kinds[node_id] == "decision"
                and any(not edge.label for edge in branches)
            ):
                raise ValueError("edges.label: each decision branch needs its condition")
            if (
                len(branches) > 1
                and kinds[node_id] == "step"
                and any(edge.label for edge in branches)
            ):
                raise ValueError("nodes.kind: conditional branches must come from a decision")
        reached: set[str] = set()
        pending = [self.nodes[0].id]
        while pending:
            node_id = pending.pop()
            if node_id not in reached:
                reached.add(node_id)
                pending.extend(adjacent[node_id] - reached)
        if reached != kinds.keys():
            raise ValueError("edges: connect every step and decision into one process")
        return self


class DiagramResult(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    kind: Literal["diagram"]
    schema_version: Literal[1]
    graph: DiagramGraph

    @field_validator("schema_version", mode="before")
    @classmethod
    def integer_version(cls, value: object) -> object:
        if type(value) is not int:
            raise ValueError("schema_version must be an integer")
        return value


class DiagramReference(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    message_id: UUID
    version_id: UUID


class SavedDiagram(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    schema_version: Literal[1] = 1
    version_id: UUID
    parent_version_id: UUID | None = None
    graph: DiagramGraph
    source_refs: list[DiagramSource] = Field(default_factory=list, max_length=16)


class DiagramBasis(BaseModel):
    model_config = ConfigDict(extra="forbid")
    kind: Literal["message", "documents", "revision"]
    reads: list[UUID] = Field(default_factory=list, max_length=8)
    parent_version_id: UUID | None = None

    @model_validator(mode="after")
    def valid_basis(self) -> "DiagramBasis":
        if self.kind == "message" and (self.reads or self.parent_version_id):
            raise ValueError("message basis cannot carry resource references")
        if self.kind == "documents" and (not self.reads or self.parent_version_id):
            raise ValueError("documents basis requires only completed read references")
        if self.kind == "revision" and self.parent_version_id is None:
            raise ValueError("revision basis requires the loaded parent version")
        return self


def diagram_schema() -> dict:
    return DiagramResult.model_json_schema()


def outline(graph: DiagramGraph) -> str:
    labels = {node.id: node.label for node in graph.nodes}
    lines = [graph.title]
    lines.extend(f"{index}. {node.label}" for index, node in enumerate(graph.nodes, start=1))
    for edge in graph.edges:
        condition = f" ({edge.label})" if edge.label else ""
        lines.append(f"{labels[edge.source]} → {labels[edge.to]}{condition}")
    return "\n".join(lines)
