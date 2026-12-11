"""OpenAlex /works response models (CC0), shared by the training and final scenarios."""

from dataclasses import dataclass, field
from datetime import date, datetime
from enum import Enum
from typing import Any


class AuthorPosition(Enum):
    FIRST = 'first'
    MIDDLE = 'middle'
    LAST = 'last'


class OaStatus(Enum):
    DIAMOND = 'diamond'
    GOLD = 'gold'
    GREEN = 'green'
    HYBRID = 'hybrid'
    BRONZE = 'bronze'
    CLOSED = 'closed'


class LocationVersion(Enum):
    SUBMITTED = 'submittedVersion'
    ACCEPTED = 'acceptedVersion'
    PUBLISHED = 'publishedVersion'


class DatePrecision(Enum):
    DAY = 'day'
    MONTH = 'month'
    YEAR = 'year'


@dataclass
class FilterRow:
    column_id: str
    value: Any  # str | int | bool depending on the column


@dataclass
class Oqo:
    get_rows: str
    filter_rows: list[FilterRow] = field(default_factory=list)


@dataclass
class XQuery:
    oql: str
    x_new_oql: str
    oqo: Oqo
    url: str
    order: str
    order_default: bool


@dataclass
class Meta:
    count: int
    db_response_time_ms: int
    page: int
    per_page: int
    groups_count: int | None = None
    notice: str | None = None
    x_query: XQuery | None = None
    cost_usd: float | None = None


@dataclass
class DehydratedAuthor:
    display_name: str
    id: str | None = None
    orcid: str | None = None
    type: str | None = None
    observed_orcids: list[str] = field(default_factory=list)


@dataclass
class DehydratedInstitution:
    id: str
    display_name: str
    ror: str | None
    country_code: str | None
    type: str
    lineage: list[str] = field(default_factory=list)


@dataclass
class Affiliation:
    raw_affiliation_string: str
    institution_ids: list[str] = field(default_factory=list)


@dataclass
class IdName:
    id: str
    display_name: str


@dataclass
class Authorship:
    author_position: AuthorPosition
    author: DehydratedAuthor
    institutions: list[DehydratedInstitution]
    countries: list[str]
    is_corresponding: bool
    raw_author_name: str
    raw_affiliation_strings: list[str]
    affiliations: list[Affiliation]
    raw_orcid: str | None = None
    acted_on_behalf_of: list[IdName] = field(default_factory=list)
    contributor_roles: list[IdName] = field(default_factory=list)


@dataclass
class DehydratedSource:
    id: str
    display_name: str
    type: str
    is_oa: bool
    is_in_doaj: bool
    is_core: bool
    issn_l: str | None = None
    issn: list[str] | None = None
    host_organization: str | None = None
    host_organization_name: str | None = None
    host_organization_lineage: list[str] = field(default_factory=list)
    host_organization_lineage_names: list[str] = field(default_factory=list)
    is_suspected_hijacked: bool = False
    listed_in: list[str] = field(default_factory=list)


@dataclass
class Location:
    id: str
    is_oa: bool
    landing_page_url: str
    is_accepted: bool
    is_published: bool
    pdf_url: str | None = None
    source: DehydratedSource | None = None
    license: str | None = None
    license_id: str | None = None
    version: LocationVersion | None = None
    doi: str | None = None
    raw_source_name: str | None = None
    raw_type: str | None = None


@dataclass
class OpenAccess:
    is_oa: bool
    oa_status: OaStatus
    any_repository_has_fulltext: bool
    oa_url: str | None = None


@dataclass
class Apc:
    value: int
    currency: str
    value_usd: int | None = None


@dataclass
class Biblio:
    volume: str | None = None
    issue: str | None = None
    first_page: str | None = None
    last_page: str | None = None


@dataclass
class CitationPercentile:
    value: float
    is_in_top_1_percent: bool
    is_in_top_10_percent: bool


@dataclass
class PercentileYear:
    min: int
    max: int


@dataclass
class Topic:
    id: str
    display_name: str
    score: float
    subfield: IdName
    field: IdName
    domain: IdName


@dataclass
class ScoredTag:
    id: str
    display_name: str
    score: float


@dataclass
class Concept:
    id: str
    wikidata: str
    display_name: str
    level: int
    score: float


@dataclass
class Mesh:
    descriptor_ui: str
    descriptor_name: str
    is_major_topic: bool
    qualifier_ui: str | None = None
    qualifier_name: str | None = None


@dataclass
class Funder:
    id: str
    display_name: str
    ror: str | None = None


@dataclass
class Award:
    id: str
    display_name: str
    funder_award_id: str
    funder_id: str
    funder_display_name: str


@dataclass
class ParentWork:
    id: str
    display_name: str
    link_type: str


@dataclass
class HasContent:
    pdf: bool
    grobid_xml: bool


@dataclass
class ContentUrls:
    pdf: str | None = None
    grobid_xml: str | None = None


@dataclass
class WorkIds:
    openalex: str
    doi: str | None = None
    mag: str | None = None
    pmid: str | None = None
    pmcid: str | None = None
    arxiv: str | None = None
    isbn: list[str] | None = None


@dataclass
class YearCount:
    year: int
    cited_by_count: int


@dataclass
class Work:
    id: str
    doi: str | None
    title: str | None
    display_name: str | None
    publication_year: int
    publication_date: date
    language: str | None
    type: str
    ids: WorkIds
    primary_location: Location | None
    open_access: OpenAccess
    authorships: list[Authorship]
    cited_by_count: int
    biblio: Biblio
    is_retracted: bool
    is_paratext: bool
    locations_count: int
    locations: list[Location]
    referenced_works_count: int
    referenced_works: list[str]
    related_works: list[str]
    counts_by_year: list[YearCount]
    updated_date: datetime
    created_date: datetime
    cited_by_api_url: str
    publication_date_precision: DatePrecision | None = None
    best_oa_location: Location | None = None
    # word -> positions; free-form map whose keys are abstract tokens (non-ASCII for ru/ja/zh)
    abstract_inverted_index: dict[str, list[int]] | None = None
    alternate_titles: list[str] = field(default_factory=list)
    indexed_in: list[str] = field(default_factory=list)
    institutions_distinct_count: int = 0
    countries_distinct_count: int = 0
    corresponding_author_ids: list[str] = field(default_factory=list)
    corresponding_institution_ids: list[str] = field(default_factory=list)
    is_authors_truncated: bool = False
    apc_list: Apc | None = None
    apc_paid: Apc | None = None
    fwci: float | None = None
    has_fulltext: bool = False
    has_content: HasContent | None = None
    content_urls: ContentUrls | None = None
    citation_normalized_percentile: CitationPercentile | None = None
    cited_by_percentile_year: PercentileYear | None = None
    primary_topic: Topic | None = None
    topics: list[Topic] = field(default_factory=list)
    keywords: list[ScoredTag] = field(default_factory=list)
    concepts: list[Concept] = field(default_factory=list)
    mesh: list[Mesh] = field(default_factory=list)
    sustainable_development_goals: list[ScoredTag] = field(default_factory=list)
    study_designs: list[IdName] = field(default_factory=list)
    funders: list[Funder] = field(default_factory=list)
    awards: list[Award] = field(default_factory=list)
    parent_works: list[ParentWork] = field(default_factory=list)
    child_works_count: int = 0
    lineage: list[str] = field(default_factory=list)
    reviewed_by_count: int = 0
    is_xpac: bool = False
    is_traditional: bool = True
    is_pulled: bool = False
    pull_notice_works: list[str] = field(default_factory=list)
    institutions: list[DehydratedInstitution] = field(default_factory=list)


@dataclass
class WorksResponse:
    meta: Meta
    results: list[Work]
    group_by: list[Any] = field(default_factory=list)
