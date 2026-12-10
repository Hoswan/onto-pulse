"""BYOO (Bring Your Own Ontology) W3C OWL 2 / Turtle Importer with strict trust boundaries."""

from __future__ import annotations

import uuid
from typing import Any

from pyoxigraph import RdfFormat, Store
from rdflib import Graph, URIRef
from rdflib.namespace import OWL, RDF, RDFS, SKOS
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ontopulse.models.enums import LifecycleStatus, OntologyKind, RelationCardinality
from ontopulse.models.orm import Ontology, OntologyClass, OntologyProperty, OntologyRelation
from ontopulse.w3c.codec import normalize_xsd_type


def _local_name(uri: str) -> str:
    if "#" in uri:
        return uri.rsplit("#", 1)[-1]
    return uri.rstrip("/").rsplit("/", 1)[-1]


async def import_ontology_turtle(
    session: AsyncSession,
    namespace_id: uuid.UUID,
    slug: str,
    name: str,
    turtle_content: str,
    publish_immediately: bool = False,
) -> dict[str, Any]:
    """Parse an OWL 2 / RDF Turtle document via pyoxigraph + rdflib and persist as BYOO Ontology.

    Security & Trust Boundary:
    - Any caller-asserted `isMapped` marker is ignored; imported classes always start with
      `is_mapped = False` until grounded to a verified physical SQL table.
    """
    # Strict Rust pyoxigraph syntax check first
    store = Store()
    store.load(turtle_content.encode("utf-8"), RdfFormat.TURTLE)

    g = Graph()
    g.parse(data=turtle_content, format="turtle")

    existing = await session.scalar(
        select(Ontology).where(Ontology.namespace_id == namespace_id, Ontology.slug == slug)
    )
    if existing is not None:
        raise ValueError(f"Ontology slug '{slug}' already exists in this namespace")

    onto_subjects = list(g.subjects(RDF.type, OWL.Ontology))
    base_iri = (str(onto_subjects[0]) + "#") if onto_subjects else f"https://ontopulse.dev/byoo/{slug}#"

    status = LifecycleStatus.PUBLISHED if publish_immediately else LifecycleStatus.DRAFT
    onto = Ontology(
        namespace_id=namespace_id,
        slug=slug,
        name=name,
        base_iri=base_iri,
        description=f"Imported BYOO W3C OWL/Turtle ontology ({len(g)} triples)",
        kind=OntologyKind.BYOO,
        status=status,
        version=1,
    )
    session.add(onto)
    await session.flush()

    # 1. Import Classes
    class_by_iri: dict[str, OntologyClass] = {}
    for cls_subj in g.subjects(RDF.type, OWL.Class):
        if not isinstance(cls_subj, URIRef):
            continue
        iri = str(cls_subj)
        cls_name = _local_name(iri)
        label = str(next(g.objects(cls_subj, RDFS.label), cls_name))
        comment = str(next(g.objects(cls_subj, RDFS.comment), ""))
        syns = [str(o) for o in g.objects(cls_subj, SKOS.altLabel)]

        cls_obj = OntologyClass(
            namespace_id=namespace_id,
            ontology_id=onto.id,
            iri=iri,
            name=cls_name,
            display_name=label,
            description=comment,
            domain_tag="byoo",
            synonyms=syns,
            is_mapped=False,  # Server-derived trust boundary: never trust caller-supplied isMapped
            human_pinned=True,
            status=status,
        )
        session.add(cls_obj)
        await session.flush()
        class_by_iri[iri] = cls_obj

    # Wire rdfs:subClassOf links
    for iri, cls_obj in class_by_iri.items():
        for parent_obj in g.objects(URIRef(iri), RDFS.subClassOf):
            if str(parent_obj) in class_by_iri:
                cls_obj.parent_class_id = class_by_iri[str(parent_obj)].id
                break

    # 2. Import DatatypeProperties
    props_count = 0
    for prop_subj in g.subjects(RDF.type, OWL.DatatypeProperty):
        if not isinstance(prop_subj, URIRef):
            continue
        domain_obj = next(g.objects(prop_subj, RDFS.domain), None)
        if domain_obj is None or str(domain_obj) not in class_by_iri:
            continue
        range_obj = next(g.objects(prop_subj, RDFS.range), None)
        raw_xsd = f"xsd:{_local_name(str(range_obj))}" if range_obj else "xsd:string"
        canonical_xsd, _ = normalize_xsd_type(raw_xsd)

        session.add(
            OntologyProperty(
                class_id=class_by_iri[str(domain_obj)].id,
                iri=str(prop_subj),
                name=_local_name(str(prop_subj)),
                xsd_type=canonical_xsd,
                description=str(next(g.objects(prop_subj, RDFS.comment), "")),
                human_pinned=True,
            )
        )
        props_count += 1

    # 3. Import ObjectProperties (Relations)
    rels_count = 0
    for rel_subj in g.subjects(RDF.type, OWL.ObjectProperty):
        if not isinstance(rel_subj, URIRef):
            continue
        dom = next(g.objects(rel_subj, RDFS.domain), None)
        rng = next(g.objects(rel_subj, RDFS.range), None)
        if dom is None or rng is None:
            continue
        if str(dom) not in class_by_iri or str(rng) not in class_by_iri:
            continue
        session.add(
            OntologyRelation(
                namespace_id=namespace_id,
                ontology_id=onto.id,
                iri=str(rel_subj),
                name=_local_name(str(rel_subj)),
                source_class_id=class_by_iri[str(dom)].id,
                target_class_id=class_by_iri[str(rng)].id,
                cardinality=RelationCardinality.MANY_TO_ONE,
                description=str(next(g.objects(rel_subj, RDFS.comment), "")),
                human_pinned=True,
                status=status,
            )
        )
        rels_count += 1

    await session.flush()
    return {
        "ontology_id": str(onto.id),
        "slug": onto.slug,
        "status": onto.status,
        "classes_imported": len(class_by_iri),
        "properties_imported": props_count,
        "relations_imported": rels_count,
    }
