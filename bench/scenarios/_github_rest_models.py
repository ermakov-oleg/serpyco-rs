"""Models for GitHub REST API responses, written from the public OpenAPI description."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Annotated, Any

from serpyco_rs.metadata import Alias


@dataclass(kw_only=True)
class IssueStatus:
    id: int
    name: str
    category: str


class StateReason(Enum):
    COMPLETED = 'completed'
    REOPENED = 'reopened'
    NOT_PLANNED = 'not_planned'
    DUPLICATE = 'duplicate'


@dataclass(kw_only=True, slots=True)
class SimpleUser:
    name: str | None = None
    email: str | None = None
    login: str
    id: int
    node_id: str
    avatar_url: str
    gravatar_id: str | None = None
    url: str
    html_url: str
    followers_url: str
    following_url: str
    gists_url: str
    starred_url: str
    subscriptions_url: str
    organizations_url: str
    repos_url: str
    events_url: str
    received_events_url: str
    type: str
    site_admin: bool
    starred_at: str | None = None
    user_view_type: str | None = None


@dataclass(kw_only=True, slots=True)
class IssueLabel:
    id: int | None = None
    node_id: str | None = None
    url: str | None = None
    name: str | None = None
    description: str | None = None
    color: str | None = None
    default: bool | None = None
    archived_by: SimpleUser | None = None


class State(Enum):
    OPEN = 'open'
    CLOSED = 'closed'


@dataclass(kw_only=True, slots=True)
class Milestone:
    url: str
    html_url: str
    labels_url: str
    id: int
    node_id: str
    number: int
    state: State
    title: str
    description: str | None = None
    creator: SimpleUser | None = None
    open_issues: int
    closed_issues: int
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    due_on: datetime | None = None


@dataclass(kw_only=True)
class IssuePullRequest:
    merged_at: datetime | None = None
    diff_url: str | None = None
    html_url: str | None = None
    patch_url: str | None = None
    url: str | None = None


class Color(Enum):
    GRAY = 'gray'
    BLUE = 'blue'
    GREEN = 'green'
    YELLOW = 'yellow'
    ORANGE = 'orange'
    RED = 'red'
    PINK = 'pink'
    PURPLE = 'purple'


@dataclass(kw_only=True)
class IssueType:
    id: int
    node_id: str
    name: str
    description: str | None = None
    color: Color | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    is_enabled: bool | None = None


@dataclass(kw_only=True, frozen=True)
class LicenseSimple:
    key: str
    name: str
    url: str | None = None
    spdx_id: str | None = None
    node_id: str
    html_url: str | None = None


@dataclass(kw_only=True)
class RepositoryPermissions:
    admin: bool
    pull: bool
    triage: bool | None = None
    push: bool
    maintain: bool | None = None


class PullRequestCreationPolicy(Enum):
    ALL = 'all'
    COLLABORATORS_ONLY = 'collaborators_only'


class SquashMergeCommitTitle(Enum):
    PR_TITLE = 'PR_TITLE'
    COMMIT_OR_PR_TITLE = 'COMMIT_OR_PR_TITLE'


class SquashMergeCommitMessage(Enum):
    PR_BODY = 'PR_BODY'
    COMMIT_MESSAGES = 'COMMIT_MESSAGES'
    BLANK = 'BLANK'


class MergeCommitTitle(Enum):
    PR_TITLE = 'PR_TITLE'
    MERGE_MESSAGE = 'MERGE_MESSAGE'


class MergeCommitMessage(Enum):
    PR_BODY = 'PR_BODY'
    PR_TITLE = 'PR_TITLE'
    BLANK = 'BLANK'


@dataclass(kw_only=True)
class RepositoryCodeSearchIndexStatus:
    lexical_search_ok: bool | None = None
    lexical_commit_sha: str | None = None


@dataclass(kw_only=True)
class Repository:
    id: int
    node_id: str
    name: str
    full_name: str
    license: LicenseSimple | None = None
    forks: int
    permissions: RepositoryPermissions | None = None
    owner: SimpleUser
    private: bool
    html_url: str
    description: str | None = None
    fork: bool
    url: str
    archive_url: str
    assignees_url: str
    blobs_url: str
    branches_url: str
    collaborators_url: str
    comments_url: str
    commits_url: str
    compare_url: str
    contents_url: str
    contributors_url: str
    deployments_url: str
    downloads_url: str
    events_url: str
    forks_url: str
    git_commits_url: str
    git_refs_url: str
    git_tags_url: str
    git_url: str
    issue_comment_url: str
    issue_events_url: str
    issues_url: str
    keys_url: str
    labels_url: str
    languages_url: str
    merges_url: str
    milestones_url: str
    notifications_url: str
    pulls_url: str
    releases_url: str
    ssh_url: str
    stargazers_url: str
    statuses_url: str
    subscribers_url: str
    subscription_url: str
    tags_url: str
    teams_url: str
    trees_url: str
    clone_url: str
    mirror_url: str | None = None
    hooks_url: str
    svn_url: str
    homepage: str | None = None
    language: str | None = None
    forks_count: int
    stargazers_count: int
    watchers_count: int
    size: int
    default_branch: str
    open_issues_count: int
    is_template: bool | None = None
    topics: list[str] | None = None
    has_issues: bool
    has_projects: bool
    has_wiki: bool
    has_pages: bool
    has_downloads: bool
    has_discussions: bool | None = None
    has_pull_requests: bool | None = None
    pull_request_creation_policy: PullRequestCreationPolicy | None = None
    archived: bool
    disabled: bool
    visibility: str | None = None
    pushed_at: datetime | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None
    allow_rebase_merge: bool | None = None
    temp_clone_token: str | None = None
    allow_squash_merge: bool | None = None
    allow_auto_merge: bool | None = None
    delete_branch_on_merge: bool | None = None
    allow_update_branch: bool | None = None
    use_squash_pr_title_as_default: bool | None = None
    squash_merge_commit_title: SquashMergeCommitTitle | None = None
    squash_merge_commit_message: SquashMergeCommitMessage | None = None
    merge_commit_title: MergeCommitTitle | None = None
    merge_commit_message: MergeCommitMessage | None = None
    allow_merge_commit: bool | None = None
    allow_forking: bool | None = None
    web_commit_signoff_required: bool | None = None
    open_issues: int
    watchers: int
    master_branch: str | None = None
    starred_at: str | None = None
    anonymous_access_enabled: bool | None = None
    code_search_index_status: RepositoryCodeSearchIndexStatus | None = None


@dataclass(kw_only=True)
class Enterprise:
    description: str | None = None
    html_url: str
    website_url: str | None = None
    id: int
    node_id: str
    name: str
    slug: str
    created_at: datetime | None = None
    updated_at: datetime | None = None
    avatar_url: str


@dataclass(kw_only=True)
class IntegrationPermissions:
    issues: str | None = None
    checks: str | None = None
    metadata: str | None = None
    contents: str | None = None
    deployments: str | None = None


@dataclass(kw_only=True)
class Integration:
    id: int
    slug: str | None = None
    node_id: str
    client_id: str | None = None
    owner: SimpleUser | Enterprise
    name: str
    description: str | None = None
    external_url: str
    html_url: str
    created_at: datetime
    updated_at: datetime
    permissions: IntegrationPermissions
    events: list[str]
    installations_count: int | None = None


class AuthorAssociation(Enum):
    COLLABORATOR = 'COLLABORATOR'
    CONTRIBUTOR = 'CONTRIBUTOR'
    FIRST_TIMER = 'FIRST_TIMER'
    FIRST_TIME_CONTRIBUTOR = 'FIRST_TIME_CONTRIBUTOR'
    MANNEQUIN = 'MANNEQUIN'
    MEMBER = 'MEMBER'
    NONE = 'NONE'
    OWNER = 'OWNER'


@dataclass(kw_only=True)
class ReactionRollup:
    url: str
    total_count: int
    plus_one: Annotated[int, Alias('+1')]
    minus_one: Annotated[int, Alias('-1')]
    laugh: int
    confused: int
    heart: int
    hooray: int
    eyes: int
    rocket: int


@dataclass(kw_only=True)
class SubIssuesSummary:
    total: int
    completed: int
    percent_completed: int


@dataclass(kw_only=True)
class IssueComment:
    id: int
    node_id: str
    url: str
    body: str | None = None
    body_text: str | None = None
    body_html: str | None = None
    html_url: str
    user: SimpleUser | None = None
    created_at: datetime
    updated_at: datetime
    issue_url: str
    author_association: AuthorAssociation | None = None
    performed_via_github_app: Integration | None = None
    reactions: ReactionRollup | None = None


@dataclass(kw_only=True)
class IssueDependenciesSummary:
    blocked_by: int
    blocking: int
    total_blocked_by: int
    total_blocking: int


@dataclass(kw_only=True, slots=True)
class Issue:
    id: int
    node_id: str
    url: str
    repository_url: str
    labels_url: str
    comments_url: str
    events_url: str
    html_url: str
    number: int
    state: State
    status: IssueStatus | None = None
    state_reason: StateReason | None = None
    title: str
    body: str | None = None
    user: SimpleUser | None = None
    labels: list[IssueLabel | str]
    assignee: SimpleUser | None = None
    assignees: list[SimpleUser] | None = None
    milestone: Milestone | None = None
    locked: bool
    active_lock_reason: str | None = None
    comments: int
    pull_request: IssuePullRequest | None = None
    closed_at: datetime | None = None
    created_at: datetime
    updated_at: datetime
    draft: bool | None = None
    closed_by: SimpleUser | None = None
    body_html: str | None = None
    body_text: str | None = None
    timeline_url: str | None = None
    type: IssueType | None = None
    repository: Repository | None = None
    performed_via_github_app: Integration | None = None
    author_association: AuthorAssociation | None = None
    reactions: ReactionRollup | None = None
    sub_issues_summary: SubIssuesSummary | None = None
    parent_issue_url: str | None = None
    pinned_comment: IssueComment | None = None
    issue_dependencies_summary: IssueDependenciesSummary | None = None


@dataclass(kw_only=True)
class FullRepositoryPermissions:
    admin: bool
    maintain: bool | None = None
    push: bool
    triage: bool | None = None
    pull: bool


@dataclass(kw_only=True)
class CodeOfConductSimple:
    url: str
    key: str
    name: str
    html_url: str | None = None


class Status(Enum):
    ENABLED = 'enabled'
    DISABLED = 'disabled'


@dataclass(kw_only=True)
class SecurityFeature:
    status: Status | None = None


class ReviewerType(Enum):
    TEAM = 'TEAM'
    ROLE = 'ROLE'


class Mode(Enum):
    ALWAYS = 'ALWAYS'
    EXEMPT = 'EXEMPT'


@dataclass(kw_only=True)
class SecurityAndAnalysisSecretScanningDelegatedBypassOptionsReviewers:
    reviewer_id: int
    reviewer_type: ReviewerType
    mode: Mode | None = None


@dataclass(kw_only=True)
class SecurityAndAnalysisSecretScanningDelegatedBypassOptions:
    reviewers: list[SecurityAndAnalysisSecretScanningDelegatedBypassOptionsReviewers] | None = None


@dataclass(kw_only=True)
class SecurityAndAnalysis:
    advanced_security: SecurityFeature | None = None
    code_security: SecurityFeature | None = None
    dependabot_security_updates: SecurityFeature | None = None
    secret_scanning: SecurityFeature | None = None
    secret_scanning_push_protection: SecurityFeature | None = None
    secret_scanning_non_provider_patterns: SecurityFeature | None = None
    secret_scanning_ai_detection: SecurityFeature | None = None
    secret_scanning_delegated_alert_dismissal: SecurityFeature | None = None
    secret_scanning_delegated_bypass: SecurityFeature | None = None
    secret_scanning_delegated_bypass_options: SecurityAndAnalysisSecretScanningDelegatedBypassOptions | None = None


@dataclass(kw_only=True)
class FullRepository:
    id: int
    node_id: str
    name: str
    full_name: str
    owner: SimpleUser
    private: bool
    html_url: str
    description: str | None = None
    fork: bool
    url: str
    archive_url: str
    assignees_url: str
    blobs_url: str
    branches_url: str
    collaborators_url: str
    comments_url: str
    commits_url: str
    compare_url: str
    contents_url: str
    contributors_url: str
    deployments_url: str
    downloads_url: str
    events_url: str
    forks_url: str
    git_commits_url: str
    git_refs_url: str
    git_tags_url: str
    git_url: str
    issue_comment_url: str
    issue_events_url: str
    issues_url: str
    keys_url: str
    labels_url: str
    languages_url: str
    merges_url: str
    milestones_url: str
    notifications_url: str
    pulls_url: str
    releases_url: str
    ssh_url: str
    stargazers_url: str
    statuses_url: str
    subscribers_url: str
    subscription_url: str
    tags_url: str
    teams_url: str
    trees_url: str
    clone_url: str
    mirror_url: str | None = None
    hooks_url: str
    svn_url: str
    homepage: str | None = None
    language: str | None = None
    forks_count: int
    stargazers_count: int
    watchers_count: int
    size: int
    default_branch: str
    open_issues_count: int
    is_template: bool | None = None
    topics: list[str] | None = None
    has_issues: bool
    has_projects: bool
    has_wiki: bool
    has_pages: bool
    has_downloads: bool | None = None
    has_discussions: bool | None = None
    has_pull_requests: bool | None = None
    pull_request_creation_policy: PullRequestCreationPolicy | None = None
    archived: bool
    disabled: bool
    visibility: str | None = None
    pushed_at: datetime
    created_at: datetime
    updated_at: datetime
    permissions: FullRepositoryPermissions | None = None
    allow_rebase_merge: bool | None = None
    template_repository: Repository | None = None
    temp_clone_token: str | None = None
    allow_squash_merge: bool | None = None
    allow_auto_merge: bool | None = None
    delete_branch_on_merge: bool | None = None
    allow_merge_commit: bool | None = None
    allow_update_branch: bool | None = None
    use_squash_pr_title_as_default: bool | None = None
    squash_merge_commit_title: SquashMergeCommitTitle | None = None
    squash_merge_commit_message: SquashMergeCommitMessage | None = None
    merge_commit_title: MergeCommitTitle | None = None
    merge_commit_message: MergeCommitMessage | None = None
    allow_forking: bool | None = None
    web_commit_signoff_required: bool | None = None
    subscribers_count: int
    network_count: int
    license: LicenseSimple | None = None
    organization: SimpleUser | None = None
    parent: Repository | None = None
    source: Repository | None = None
    forks: int
    master_branch: str | None = None
    open_issues: int
    watchers: int
    anonymous_access_enabled: bool | None = None
    code_of_conduct: CodeOfConductSimple | None = None
    security_and_analysis: SecurityAndAnalysis | None = None
    custom_properties: dict[str, Any] | None = None


@dataclass(kw_only=True, slots=True)
class Label:
    id: int
    node_id: str
    url: str
    name: str
    description: str
    color: str
    default: bool
    archived_by: SimpleUser | None = None


@dataclass(kw_only=True)
class TeamPermissions:
    pull: bool
    triage: bool
    push: bool
    maintain: bool
    admin: bool


class Type(Enum):
    ENTERPRISE = 'enterprise'
    ORGANIZATION = 'organization'


class AccessSource(Enum):
    DIRECT = 'direct'
    ORGANIZATION = 'organization'
    ENTERPRISE = 'enterprise'


@dataclass(kw_only=True)
class TeamSimple:
    id: int
    node_id: str
    url: str
    members_url: str
    name: str
    description: str | None = None
    permission: str
    privacy: str | None = None
    notification_setting: str | None = None
    html_url: str
    repositories_url: str
    slug: str
    ldap_dn: str | None = None
    type: Type
    organization_id: int | None = None
    enterprise_id: int | None = None


@dataclass(kw_only=True)
class Team:
    id: int
    node_id: str
    name: str
    slug: str
    description: str | None = None
    privacy: str | None = None
    notification_setting: str | None = None
    permission: str
    permissions: TeamPermissions | None = None
    url: str
    html_url: str
    members_url: str
    repositories_url: str
    type: Type | None = None
    access_source: AccessSource | None = None
    organization_id: int | None = None
    enterprise_id: int | None = None
    parent: TeamSimple | None = None


@dataclass(kw_only=True)
class PrBranch:
    label: str
    ref: str
    repo: Repository
    sha: str
    user: SimpleUser | None = None


@dataclass(kw_only=True)
class Link:
    href: str


@dataclass(kw_only=True)
class PrLinks:
    comments: Link
    commits: Link
    statuses: Link
    html: Link
    issue: Link
    review_comments: Link
    review_comment: Link
    self_: Annotated[Link, Alias('self')]


class MergeMethod(Enum):
    MERGE = 'merge'
    SQUASH = 'squash'
    REBASE = 'rebase'


@dataclass(kw_only=True)
class AutoMerge:
    enabled_by: SimpleUser
    merge_method: MergeMethod
    commit_title: str
    commit_message: str


@dataclass(kw_only=True)
class PullRequestStackBase:
    ref: str
    sha: str


@dataclass(kw_only=True)
class PullRequestStack:
    base: PullRequestStackBase
    size: int | None = None
    position: int | None = None
    id: int | None = None
    number: int | None = None


@dataclass(kw_only=True, slots=True)
class PullRequestSimple:
    url: str
    id: int
    node_id: str
    html_url: str
    diff_url: str
    patch_url: str
    issue_url: str
    commits_url: str
    review_comments_url: str
    review_comment_url: str
    comments_url: str
    statuses_url: str
    number: int
    state: State
    locked: bool
    title: str
    user: SimpleUser | None = None
    body: str | None = None
    labels: list[Label]
    milestone: Milestone | None = None
    active_lock_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    merged_at: datetime | None = None
    merge_commit_sha: str | None = None
    assignee: SimpleUser | None = None
    assignees: list[SimpleUser] | None = None
    requested_reviewers: list[SimpleUser] | None = None
    requested_teams: list[Team] | None = None
    head: PrBranch
    base: PrBranch
    links: Annotated[PrLinks, Alias('_links')]
    author_association: AuthorAssociation
    auto_merge: AutoMerge | None
    stack: PullRequestStack | None = None
    draft: bool | None = None


@dataclass(kw_only=True, slots=True)
class PullRequestLabels:
    id: int
    node_id: str
    url: str
    name: str
    description: str | None = None
    color: str
    default: bool
    archived_by: SimpleUser | None = None


@dataclass(kw_only=True)
class PullRequestHead:
    label: str
    ref: str
    repo: Repository
    sha: str
    user: SimpleUser


@dataclass(kw_only=True, slots=True)
class PullRequest:
    url: str
    id: int
    node_id: str
    html_url: str
    diff_url: str
    patch_url: str
    issue_url: str
    commits_url: str
    review_comments_url: str
    review_comment_url: str
    comments_url: str
    statuses_url: str
    number: int
    state: State
    locked: bool
    title: str
    user: SimpleUser
    body: str | None = None
    labels: list[PullRequestLabels]
    milestone: Milestone | None = None
    active_lock_reason: str | None = None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    merged_at: datetime | None = None
    merge_commit_sha: str | None = None
    assignee: SimpleUser | None = None
    assignees: list[SimpleUser] | None = None
    requested_reviewers: list[SimpleUser] | None = None
    requested_teams: list[TeamSimple] | None = None
    head: PullRequestHead
    base: PullRequestHead
    links: Annotated[PrLinks, Alias('_links')]
    author_association: AuthorAssociation
    auto_merge: AutoMerge | None
    stack: PullRequestStack | None = None
    draft: bool | None = None
    merged: bool
    mergeable: bool | None = None
    rebaseable: bool | None = None
    mergeable_state: str
    merged_by: SimpleUser | None = None
    comments: int
    review_comments: int
    maintainer_can_modify: bool
    commits: int
    additions: int
    deletions: int
    changed_files: int


@dataclass(kw_only=True)
class GitUser:
    name: str | None = None
    email: str | None = None
    date: datetime | None = None


@dataclass(kw_only=True)
class CommitCommitTree:
    sha: str
    url: str


@dataclass(kw_only=True)
class Verification:
    verified: bool
    reason: str
    payload: str | None = None
    signature: str | None = None
    verified_at: str | None = None


@dataclass(kw_only=True)
class CommitCommit:
    url: str
    author: GitUser | None = None
    committer: GitUser | None = None
    message: str
    comment_count: int
    tree: CommitCommitTree
    verification: Verification | None = None


@dataclass(kw_only=True)
class EmptyObject:
    pass


@dataclass(kw_only=True)
class CommitParents:
    sha: str
    url: str
    html_url: str | None = None


@dataclass(kw_only=True)
class CommitStats:
    additions: int | None = None
    deletions: int | None = None
    total: int | None = None


class DiffEntryStatus(Enum):
    ADDED = 'added'
    REMOVED = 'removed'
    MODIFIED = 'modified'
    RENAMED = 'renamed'
    COPIED = 'copied'
    CHANGED = 'changed'
    UNCHANGED = 'unchanged'


@dataclass(kw_only=True)
class DiffEntry:
    sha: str | None = None
    filename: str
    status: DiffEntryStatus
    additions: int
    deletions: int
    changes: int
    blob_url: str
    raw_url: str
    contents_url: str | None = None
    patch: str | None = None
    previous_filename: str | None = None


@dataclass(kw_only=True)
class Commit:
    url: str
    sha: str
    node_id: str
    html_url: str
    comments_url: str
    commit: CommitCommit
    author: SimpleUser | EmptyObject | None = None
    committer: SimpleUser | EmptyObject | None = None
    parents: list[CommitParents]
    stats: CommitStats | None = None
    files: list[DiffEntry] | None = None
