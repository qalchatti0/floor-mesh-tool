"""
models.py - the request/response shapes, validated by pydantic.

Why validate here when the Node backend already built the floor JSON?
Because this service is reachable on its own URL. Anything that arrives is
checked before the engine touches it, so a malformed request gets a 422 with
the exact field that is wrong instead of a KeyError deep inside the mesher.
Only the fields the engine reads are declared; extra fields pass through.
"""
from __future__ import annotations

from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field


class Point(BaseModel):
    model_config = ConfigDict(extra="allow")
    uid: str
    x: float
    y: float


class Shell(BaseModel):
    model_config = ConfigDict(extra="allow")
    uid: str
    vertices: list[str] = Field(min_length=3)
    section: Optional[str] = None


class PlanColumn(BaseModel):
    model_config = ConfigDict(extra="allow")
    uid: str
    x: float
    y: float
    section: Optional[str] = None


class PlanSegment(BaseModel):
    model_config = ConfigDict(extra="allow")
    uid: str
    kind: Literal["WALL", "BEAM"]
    x1: float
    y1: float
    x2: float
    y2: float


class Opening(BaseModel):
    model_config = ConfigDict(extra="allow")
    uid: str
    vertices: list[tuple[float, float]] = Field(min_length=3)


class Floor(BaseModel):
    model_config = ConfigDict(extra="allow")
    story_label: str
    points: list[Point]
    shells: list[Shell] = Field(min_length=1)
    plan_columns: list[PlanColumn] = []
    plan_segments: list[PlanSegment] = []
    openings: list[Opening] = []           # cut out of the slab


class LineEdit(BaseModel):
    axis: Literal["X", "Y"]
    coordinate: float
    edit_type: Literal["ADD", "REMOVE"]


class MeshParams(BaseModel):
    target_size: float = Field(400.0, gt=0, le=5000)
    snap_tol: float = Field(150.0, ge=0)
    wall_snap_tol: float = Field(40.0, ge=0)
    min_node_spacing: float = Field(6.0, ge=0)
    min_keep_fraction: float = Field(0.5, gt=0, le=1)
    smooth: bool = True
    line_edits: list[LineEdit] = []
    exclude_sections: list[str] = []
    exclude_column_sections: list[str] = ["DriftRecorder"]
    exclude_column_uids: list[str] = []
    exclude_slab_uids: list[str] = []                 # single slab parts left out of the mesh
    edge_tol: float = Field(12.0, ge=0, le=120)       # in: how far the mesh edge may stop short of the slab edge or pass it
    opening_growth: float = Field(0.0, ge=0, le=20)   # grid-bend-1.6: % an opening side may move outward
    opening_snap: float = Field(0.0, ge=0, le=60)     # in: opening sides move out to a column / wall line this close
    # step 8: user settings (names and units as engine.Params)
    mesh_core_slab: bool = True                        # False removes the slab inside cores that hold no wall / beam / column
    edge_max_side: float = Field(565.0, ge=300, le=1000)   # in: longest side of an element on the mesh edge
    min_strip: float = Field(200.0, ge=50, le=400)         # in: a strip narrower than this is a thin strip
    wall_stops: bool = True                            # a mesh line may stop at a wall (engine.Params.wall_stops)


class MeshRequest(BaseModel):
    floor: Floor
    params: MeshParams = MeshParams()
    auto_tune: bool = False
    job_id: Optional[str] = Field(None, max_length=64)     # given = the run can be stopped with POST /cancel/{job_id}


class SourceNode(BaseModel):
    model_config = ConfigDict(extra="allow")
    local_uid: int
    x: float
    y: float
    is_original: bool = False


class SourceElement(BaseModel):
    model_config = ConfigDict(extra="allow")
    local_uid: int
    nodes: list[int] = Field(min_length=4, max_length=4)


class SourceMesh(BaseModel):
    nodes: list[SourceNode] = Field(min_length=4)
    elements: list[SourceElement] = Field(min_length=1)


class MapRequest(BaseModel):
    """Copy the mesh of source_floor onto target_floor. params = the settings the source mesh was made with."""
    source_floor: Floor
    source_mesh: SourceMesh
    target_floor: Floor
    params: MeshParams = MeshParams()


class LayoutRequest(BaseModel):
    floor_a: Floor
    floor_b: Floor
