"""Models for GitHub webhook payloads, written from the public octokit/webhooks payload schemas."""

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Annotated

from serpyco_rs.metadata import Alias


class UserType(Enum):
    BOT = 'Bot'
    USER = 'User'
    ORGANIZATION = 'Organization'


@dataclass(kw_only=True, slots=True)
class User:
    login: str
    id: int
    node_id: str
    name: str | None = None
    email: str | None = None
    avatar_url: str
    gravatar_id: str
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
    type: UserType
    site_admin: bool


@dataclass(kw_only=True)
class License:
    key: str
    name: str
    spdx_id: str
    url: str | None = None
    node_id: str


class Visibility(Enum):
    PUBLIC = 'public'
    PRIVATE = 'private'
    INTERNAL = 'internal'


@dataclass(kw_only=True)
class RepositoryPermissions:
    pull: bool
    push: bool
    admin: bool
    maintain: bool | None = None
    triage: bool | None = None


@dataclass(kw_only=True, slots=True)
class Repository:
    id: int
    node_id: str
    name: str
    full_name: str
    private: bool
    owner: User
    html_url: str
    description: str | None = None
    fork: bool
    url: str
    forks_url: str
    keys_url: str
    collaborators_url: str
    teams_url: str
    hooks_url: str
    issue_events_url: str
    events_url: str
    assignees_url: str
    branches_url: str
    tags_url: str
    blobs_url: str
    git_tags_url: str
    git_refs_url: str
    trees_url: str
    statuses_url: str
    languages_url: str
    stargazers_url: str
    contributors_url: str
    subscribers_url: str
    subscription_url: str
    commits_url: str
    git_commits_url: str
    comments_url: str
    issue_comment_url: str
    contents_url: str
    compare_url: str
    merges_url: str
    archive_url: str
    downloads_url: str
    issues_url: str
    pulls_url: str
    milestones_url: str
    notifications_url: str
    labels_url: str
    releases_url: str
    deployments_url: str
    created_at: datetime | int
    updated_at: datetime
    pushed_at: datetime | int | None = None
    git_url: str
    ssh_url: str
    clone_url: str
    svn_url: str
    homepage: str | None = None
    size: int
    stargazers_count: int
    watchers_count: int
    language: str | None = None
    has_issues: bool
    has_projects: bool
    has_downloads: bool
    has_wiki: bool
    has_pages: bool
    has_discussions: bool | None = None
    forks_count: int
    mirror_url: str | None = None
    archived: bool
    disabled: bool | None = None
    open_issues_count: int
    license: License | None = None
    forks: int
    open_issues: int
    watchers: int
    stargazers: int | None = None
    default_branch: str
    allow_squash_merge: bool | None = None
    allow_merge_commit: bool | None = None
    allow_rebase_merge: bool | None = None
    allow_auto_merge: bool | None = None
    allow_forking: bool | None = None
    allow_update_branch: bool | None = None
    use_squash_pr_title_as_default: bool | None = None
    squash_merge_commit_message: str | None = None
    squash_merge_commit_title: str | None = None
    merge_commit_message: str | None = None
    merge_commit_title: str | None = None
    is_template: bool
    web_commit_signoff_required: bool
    topics: list[str]
    visibility: Visibility
    delete_branch_on_merge: bool | None = None
    master_branch: str | None = None
    permissions: RepositoryPermissions | None = None
    public: bool | None = None
    organization: str | None = None
    custom_properties: dict[str, list[str] | str | None]


@dataclass(kw_only=True)
class Label:
    id: int
    node_id: str
    url: str
    name: str
    description: str | None = None
    color: str
    default: bool


class OpenClosed(Enum):
    OPEN = 'open'
    CLOSED = 'closed'


@dataclass(kw_only=True)
class Milestone:
    url: str
    html_url: str
    labels_url: str
    id: int
    node_id: str
    number: int
    title: str
    description: str | None = None
    creator: User
    open_issues: int
    closed_issues: int
    state: OpenClosed
    created_at: datetime
    updated_at: datetime
    due_on: datetime | None = None
    closed_at: datetime | None = None


class AuthorAssociation(Enum):
    COLLABORATOR = 'COLLABORATOR'
    CONTRIBUTOR = 'CONTRIBUTOR'
    FIRST_TIMER = 'FIRST_TIMER'
    FIRST_TIME_CONTRIBUTOR = 'FIRST_TIME_CONTRIBUTOR'
    MANNEQUIN = 'MANNEQUIN'
    MEMBER = 'MEMBER'
    NONE = 'NONE'
    OWNER = 'OWNER'


class ActiveLockReason(Enum):
    RESOLVED = 'resolved'
    OFF_TOPIC = 'off-topic'
    TOO_HEATED = 'too heated'
    SPAM = 'spam'


class AccessLevel(Enum):
    READ = 'read'
    WRITE = 'write'


@dataclass(kw_only=True)
class AppPermissions:
    actions: AccessLevel | None = None
    administration: AccessLevel | None = None
    blocking: AccessLevel | None = None
    checks: AccessLevel | None = None
    content_references: AccessLevel | None = None
    contents: AccessLevel | None = None
    deployments: AccessLevel | None = None
    discussions: AccessLevel | None = None
    emails: AccessLevel | None = None
    environments: AccessLevel | None = None
    followers: AccessLevel | None = None
    gpg_keys: AccessLevel | None = None
    interaction_limits: AccessLevel | None = None
    issues: AccessLevel | None = None
    keys: AccessLevel | None = None
    members: AccessLevel | None = None
    merge_queues: AccessLevel | None = None
    metadata: AccessLevel | None = None
    organization_administration: AccessLevel | None = None
    organization_hooks: AccessLevel | None = None
    organization_packages: AccessLevel | None = None
    organization_plan: AccessLevel | None = None
    organization_projects: AccessLevel | None = None
    organization_secrets: AccessLevel | None = None
    organization_self_hosted_runners: AccessLevel | None = None
    organization_user_blocking: AccessLevel | None = None
    packages: AccessLevel | None = None
    pages: AccessLevel | None = None
    plan: AccessLevel | None = None
    pull_requests: AccessLevel | None = None
    repository_hooks: AccessLevel | None = None
    repository_projects: AccessLevel | None = None
    secret_scanning_alerts: AccessLevel | None = None
    secrets: AccessLevel | None = None
    security_events: AccessLevel | None = None
    security_scanning_alert: AccessLevel | None = None
    single_file: AccessLevel | None = None
    starring: AccessLevel | None = None
    statuses: AccessLevel | None = None
    team_discussions: AccessLevel | None = None
    vulnerability_alerts: AccessLevel | None = None
    watching: AccessLevel | None = None
    workflows: AccessLevel | None = None


@dataclass(kw_only=True)
class App:
    id: int
    slug: str | None = None
    node_id: str
    owner: User
    name: str
    description: str | None = None
    external_url: str
    html_url: str
    created_at: datetime
    updated_at: datetime
    permissions: AppPermissions | None = None
    events: list[str] | None = None


@dataclass(kw_only=True)
class IssuePullRequest:
    url: str | None = None
    html_url: str | None = None
    diff_url: str | None = None
    patch_url: str | None = None
    merged_at: datetime | None = None


@dataclass(kw_only=True)
class Reactions:
    url: str
    total_count: int
    plus_one: Annotated[int, Alias('+1')]
    minus_one: Annotated[int, Alias('-1')]
    laugh: int
    hooray: int
    confused: int
    heart: int
    rocket: int
    eyes: int


@dataclass(kw_only=True)
class Issue:
    url: str
    repository_url: str
    labels_url: str
    comments_url: str
    events_url: str
    html_url: str
    id: int
    node_id: str
    number: int
    title: str
    user: User
    labels: list[Label] | None = None
    state: OpenClosed | None = None
    locked: bool | None = None
    assignee: User | None = None
    assignees: list[User]
    milestone: Milestone | None = None
    comments: int
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    author_association: AuthorAssociation
    active_lock_reason: ActiveLockReason | None = None
    draft: bool | None = None
    performed_via_github_app: App | None = None
    pull_request: IssuePullRequest | None = None
    body: str | None = None
    reactions: Reactions
    timeline_url: str | None = None
    state_reason: str | None = None


class Privacy(Enum):
    OPEN = 'open'
    CLOSED = 'closed'
    SECRET = 'secret'


class NotificationSetting(Enum):
    NOTIFICATIONS_ENABLED = 'notifications_enabled'
    NOTIFICATIONS_DISABLED = 'notifications_disabled'


@dataclass(kw_only=True)
class TeamParent:
    name: str
    id: int
    node_id: str
    slug: str
    description: str | None = None
    privacy: Privacy
    url: str
    html_url: str
    members_url: str
    repositories_url: str
    permission: str
    notification_setting: NotificationSetting | None = None


@dataclass(kw_only=True)
class Team:
    name: str
    id: int
    node_id: str
    slug: str
    description: str | None = None
    privacy: Privacy
    url: str
    html_url: str
    members_url: str
    repositories_url: str
    permission: str
    parent: TeamParent | None = None
    notification_setting: NotificationSetting | None = None


@dataclass(kw_only=True)
class PrBranch:
    label: str
    ref: str
    sha: str
    user: User
    repo: Repository | None = None


@dataclass(kw_only=True)
class PullRequestBase:
    label: str
    ref: str
    sha: str
    user: User
    repo: Repository


@dataclass(kw_only=True)
class Link:
    href: str


@dataclass(kw_only=True)
class PullRequestLinks:
    self_: Annotated[Link, Alias('self')]
    html: Link
    issue: Link
    comments: Link
    review_comments: Link
    review_comment: Link
    commits: Link
    statuses: Link


class MergeMethod(Enum):
    MERGE = 'merge'
    SQUASH = 'squash'
    REBASE = 'rebase'


@dataclass(kw_only=True)
class AutoMerge:
    enabled_by: User | None = None
    merge_method: MergeMethod
    commit_title: str | None = None
    commit_message: str | None = None


@dataclass(kw_only=True)
class PullRequest:
    url: str
    id: int
    node_id: str
    html_url: str
    diff_url: str
    patch_url: str
    issue_url: str
    number: int
    state: OpenClosed
    locked: bool
    title: str
    user: User
    body: str | None = None
    created_at: datetime
    updated_at: datetime
    closed_at: datetime | None = None
    merged_at: datetime | None = None
    merge_commit_sha: str | None = None
    assignee: User | None = None
    assignees: list[User]
    requested_reviewers: list[User | Team]
    requested_teams: list[Team]
    labels: list[Label]
    milestone: Milestone | None = None
    commits_url: str
    review_comments_url: str
    review_comment_url: str
    comments_url: str
    statuses_url: str
    head: PrBranch
    base: PullRequestBase
    links: Annotated[PullRequestLinks, Alias('_links')]
    author_association: AuthorAssociation
    auto_merge: AutoMerge | None = None
    active_lock_reason: ActiveLockReason | None = None
    draft: bool
    merged: bool | None = None
    mergeable: bool | None = None
    rebaseable: bool | None = None
    mergeable_state: str
    merged_by: User | None = None
    comments: int
    review_comments: int
    maintainer_can_modify: bool
    commits: int
    additions: int
    deletions: int
    changed_files: int


@dataclass(kw_only=True)
class InstallationLite:
    id: int
    node_id: str


@dataclass(kw_only=True)
class Organization:
    login: str
    id: int
    node_id: str
    url: str
    html_url: str | None = None
    repos_url: str
    events_url: str
    hooks_url: str
    issues_url: str
    members_url: str
    public_members_url: str
    avatar_url: str
    description: str | None = None


@dataclass(kw_only=True)
class Committer:
    name: str
    email: str | None = None
    date: datetime | None = None
    username: str | None = None


@dataclass(kw_only=True)
class Commit:
    id: str
    tree_id: str
    distinct: bool
    message: str
    timestamp: datetime
    url: str
    author: Committer
    committer: Committer
    added: list[str]
    modified: list[str]
    removed: list[str]


@dataclass(kw_only=True)
class WebhookBase:
    repository: Repository
    sender: User
    installation: InstallationLite | None = None
    organization: Organization | None = None


@dataclass(kw_only=True)
class ChangeFrom:
    from_: Annotated[str, Alias('from')]
