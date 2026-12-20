package main

import (
	"time"
)

type User struct {
	ID            string     `gorm:"column:id;primaryKey;type:text"`
	Name          string     `gorm:"column:name;not null;type:text"`
	Email         string     `gorm:"column:email;not null;unique;type:text"`
	EmailVerified bool       `gorm:"column:emailVerified;not null"`
	Image         *string    `gorm:"column:image;type:text"`
	CreatedAt     time.Time  `gorm:"column:createdAt;not null"`
	UpdatedAt     time.Time  `gorm:"column:updatedAt;not null"`
	Role          *string    `gorm:"column:role;type:text"`
	Banned        *bool      `gorm:"column:banned"`
	BanReason     *string    `gorm:"column:banReason;type:text"`
	BanExpires    *time.Time `gorm:"column:banExpires"`
}

func (User) TableName() string { return "user" }

type AuthSession struct {
	ID             string    `gorm:"column:id;primaryKey;type:text"`
	ExpiresAt      time.Time `gorm:"column:expiresAt;not null"`
	Token          string    `gorm:"column:token;not null;unique;type:text"`
	CreatedAt      time.Time `gorm:"column:createdAt;not null"`
	UpdatedAt      time.Time `gorm:"column:updatedAt;not null"`
	IPAddress      *string   `gorm:"column:ipAddress;type:text"`
	UserAgent      *string   `gorm:"column:userAgent;type:text"`
	UserID         string    `gorm:"column:userId;not null;type:text"`
	ImpersonatedBy *string   `gorm:"column:impersonatedBy;type:text"`
}

func (AuthSession) TableName() string { return "session" }

type AuthAccount struct {
	ID                    string     `gorm:"column:id;primaryKey;type:text"`
	AccountID             string     `gorm:"column:accountId;not null;type:text"`
	ProviderID            string     `gorm:"column:providerId;not null;type:text"`
	UserID                string     `gorm:"column:userId;not null;type:text"`
	AccessToken           *string    `gorm:"column:accessToken;type:text"`
	RefreshToken          *string    `gorm:"column:refreshToken;type:text"`
	IDToken               *string    `gorm:"column:idToken;type:text"`
	AccessTokenExpiresAt  *time.Time `gorm:"column:accessTokenExpiresAt"`
	RefreshTokenExpiresAt *time.Time `gorm:"column:refreshTokenExpiresAt"`
	Scope                 *string    `gorm:"column:scope;type:text"`
	Password              *string    `gorm:"column:password;type:text"`
	CreatedAt             time.Time  `gorm:"column:createdAt;not null"`
	UpdatedAt             time.Time  `gorm:"column:updatedAt;not null"`
}

func (AuthAccount) TableName() string { return "account" }

type Verification struct {
	ID         string    `gorm:"column:id;primaryKey;type:text"`
	Identifier string    `gorm:"column:identifier;not null;type:text"`
	Value      string    `gorm:"column:value;not null;type:text"`
	ExpiresAt  time.Time `gorm:"column:expiresAt;not null"`
	CreatedAt  time.Time `gorm:"column:createdAt;not null"`
	UpdatedAt  time.Time `gorm:"column:updatedAt;not null"`
}

func (Verification) TableName() string { return "verification" }

type Jwk struct {
	ID         string     `gorm:"column:id;primaryKey;type:text"`
	PublicKey  string     `gorm:"column:publicKey;not null;type:text"`
	PrivateKey string     `gorm:"column:privateKey;not null;type:text"`
	CreatedAt  time.Time  `gorm:"column:createdAt;not null"`
	ExpiresAt  *time.Time `gorm:"column:expiresAt"`
	Alg        *string    `gorm:"column:alg;type:text"`
	Crv        *string    `gorm:"column:crv;type:text"`
}

func (Jwk) TableName() string { return "jwks" }

type OauthClient struct {
	ID                               string         `gorm:"column:id;primaryKey;type:text"`
	ClientID                         string         `gorm:"column:clientId;not null;unique;type:text"`
	ClientSecret                     *string        `gorm:"column:clientSecret;type:text"`
	ClientDiscoveryID                *string        `gorm:"column:clientDiscoveryId;type:text"`
	Disabled                         *bool          `gorm:"column:disabled"`
	SkipConsent                      *bool          `gorm:"column:skipConsent"`
	EnableEndSession                 *bool          `gorm:"column:enableEndSession"`
	SubjectType                      *string        `gorm:"column:subjectType;type:text"`
	Scopes                           []string       `gorm:"column:scopes;type:json;serializer:json"`
	ClientCredentialsScopes          []string       `gorm:"column:clientCredentialsScopes;type:json;serializer:json"`
	UserID                           *string        `gorm:"column:userId;type:text"`
	CreatedAt                        *time.Time     `gorm:"column:createdAt"`
	UpdatedAt                        *time.Time     `gorm:"column:updatedAt"`
	Name                             *string        `gorm:"column:name;type:text"`
	URI                              *string        `gorm:"column:uri;type:text"`
	Icon                             *string        `gorm:"column:icon;type:text"`
	Contacts                         []string       `gorm:"column:contacts;type:json;serializer:json"`
	Tos                              *string        `gorm:"column:tos;type:text"`
	Policy                           *string        `gorm:"column:policy;type:text"`
	SoftwareID                       *string        `gorm:"column:softwareId;type:text"`
	SoftwareVersion                  *string        `gorm:"column:softwareVersion;type:text"`
	SoftwareStatement                *string        `gorm:"column:softwareStatement;type:text"`
	RedirectURIs                     []string       `gorm:"column:redirectUris;not null;type:json;serializer:json"`
	PostLogoutRedirectURIs           []string       `gorm:"column:postLogoutRedirectUris;type:json;serializer:json"`
	BackchannelLogoutURI             *string        `gorm:"column:backchannelLogoutUri;type:text"`
	BackchannelLogoutSessionRequired *bool          `gorm:"column:backchannelLogoutSessionRequired"`
	TokenEndpointAuthMethod          *string        `gorm:"column:tokenEndpointAuthMethod;type:text"`
	ApplicationType                  *string        `gorm:"column:applicationType;type:text"`
	Jwks                             map[string]any `gorm:"column:jwks;type:json;serializer:json"`
	JwksURI                          *string        `gorm:"column:jwksUri;type:text"`
	GrantTypes                       []string       `gorm:"column:grantTypes;type:json;serializer:json"`
	ResponseTypes                    []string       `gorm:"column:responseTypes;type:json;serializer:json"`
	RequirePKCE                      *bool          `gorm:"column:requirePKCE"`
	DpopBoundAccessTokens            *bool          `gorm:"column:dpopBoundAccessTokens"`
	ReferenceID                      *string        `gorm:"column:referenceId;type:text"`
	Metadata                         map[string]any `gorm:"column:metadata;type:json;serializer:json"`
}

func (OauthClient) TableName() string { return "oauthClient" }

type OauthResource struct {
	ID                            string         `gorm:"column:id;primaryKey;type:text"`
	Identifier                    string         `gorm:"column:identifier;not null;unique;type:text"`
	Name                          string         `gorm:"column:name;not null;type:text"`
	AccessTokenTTL                *int           `gorm:"column:accessTokenTtl"`
	RefreshTokenTTL               *int           `gorm:"column:refreshTokenTtl"`
	SigningAlgorithm              *string        `gorm:"column:signingAlgorithm;type:text"`
	SigningKeyID                  *string        `gorm:"column:signingKeyId;type:text"`
	AllowedScopes                 []string       `gorm:"column:allowedScopes;type:json;serializer:json"`
	CustomClaims                  map[string]any `gorm:"column:customClaims;type:json;serializer:json"`
	DpopBoundAccessTokensRequired *bool          `gorm:"column:dpopBoundAccessTokensRequired"`
	Disabled                      *bool          `gorm:"column:disabled"`
	CreatedAt                     *time.Time     `gorm:"column:createdAt"`
	UpdatedAt                     *time.Time     `gorm:"column:updatedAt"`
	PolicyVersion                 *int           `gorm:"column:policyVersion"`
	Metadata                      map[string]any `gorm:"column:metadata;type:json;serializer:json"`
}

func (OauthResource) TableName() string { return "oauthResource" }

type OauthClientResource struct {
	ID         string         `gorm:"column:id;primaryKey;type:text"`
	ClientID   string         `gorm:"column:clientId;not null;type:text"`
	ResourceID string         `gorm:"column:resourceId;not null;type:text"`
	Metadata   map[string]any `gorm:"column:metadata;type:json;serializer:json"`
	CreatedAt  *time.Time     `gorm:"column:createdAt"`
}

func (OauthClientResource) TableName() string { return "oauthClientResource" }

type OauthRefreshToken struct {
	ID                      string         `gorm:"column:id;primaryKey;type:text"`
	Token                   string         `gorm:"column:token;not null;unique;type:text"`
	ClientID                string         `gorm:"column:clientId;not null;type:text"`
	SessionID               *string        `gorm:"column:sessionId;type:text"`
	UserID                  string         `gorm:"column:userId;not null;type:text"`
	ReferenceID             *string        `gorm:"column:referenceId;type:text"`
	AuthorizationCodeID     *string        `gorm:"column:authorizationCodeId;type:text"`
	Resources               []string       `gorm:"column:resources;type:json;serializer:json"`
	RequestedUserInfoClaims []string       `gorm:"column:requestedUserInfoClaims;type:json;serializer:json"`
	ExpiresAt               *time.Time     `gorm:"column:expiresAt"`
	CreatedAt               *time.Time     `gorm:"column:createdAt"`
	Revoked                 *time.Time     `gorm:"column:revoked"`
	RotatedAt               *time.Time     `gorm:"column:rotatedAt"`
	RotationReplayResponse  *string        `gorm:"column:rotationReplayResponse;type:text"`
	RotationReplayExpiresAt *time.Time     `gorm:"column:rotationReplayExpiresAt"`
	AuthTime                *time.Time     `gorm:"column:authTime"`
	Confirmation            map[string]any `gorm:"column:confirmation;type:json;serializer:json"`
	Scopes                  []string       `gorm:"column:scopes;not null;type:json;serializer:json"`
}

func (OauthRefreshToken) TableName() string { return "oauthRefreshToken" }

type OauthAccessToken struct {
	ID                      string         `gorm:"column:id;primaryKey;type:text"`
	Token                   *string        `gorm:"column:token;unique;type:text"`
	ClientID                string         `gorm:"column:clientId;not null;type:text"`
	SessionID               *string        `gorm:"column:sessionId;type:text"`
	UserID                  *string        `gorm:"column:userId;type:text"`
	ReferenceID             *string        `gorm:"column:referenceId;type:text"`
	AuthorizationCodeID     *string        `gorm:"column:authorizationCodeId;type:text"`
	Resources               []string       `gorm:"column:resources;type:json;serializer:json"`
	RequestedUserInfoClaims []string       `gorm:"column:requestedUserInfoClaims;type:json;serializer:json"`
	RefreshID               *string        `gorm:"column:refreshId;type:text"`
	ExpiresAt               *time.Time     `gorm:"column:expiresAt"`
	CreatedAt               *time.Time     `gorm:"column:createdAt"`
	Revoked                 *time.Time     `gorm:"column:revoked"`
	Confirmation            map[string]any `gorm:"column:confirmation;type:json;serializer:json"`
	Scopes                  []string       `gorm:"column:scopes;not null;type:json;serializer:json"`
}

func (OauthAccessToken) TableName() string { return "oauthAccessToken" }

type OauthConsent struct {
	ID                      string     `gorm:"column:id;primaryKey;type:text"`
	ClientID                string     `gorm:"column:clientId;not null;type:text"`
	UserID                  *string    `gorm:"column:userId;type:text"`
	ReferenceID             *string    `gorm:"column:referenceId;type:text"`
	Resources               []string   `gorm:"column:resources;type:json;serializer:json"`
	RequestedUserInfoClaims []string   `gorm:"column:requestedUserInfoClaims;type:json;serializer:json"`
	Scopes                  []string   `gorm:"column:scopes;not null;type:json;serializer:json"`
	CreatedAt               *time.Time `gorm:"column:createdAt"`
	UpdatedAt               *time.Time `gorm:"column:updatedAt"`
}

func (OauthConsent) TableName() string { return "oauthConsent" }

type OauthClientAssertion struct {
	ID        string    `gorm:"column:id;primaryKey;type:text"`
	ExpiresAt time.Time `gorm:"column:expiresAt;not null"`
}

func (OauthClientAssertion) TableName() string { return "oauthClientAssertion" }

type OauthAuthorizationCode struct {
	ID                  string     `gorm:"column:id;primaryKey;type:text"`
	ClientID            string     `gorm:"column:clientId;not null;type:text"`
	UserID              string     `gorm:"column:userId;not null;type:text"`
	SessionID           *string    `gorm:"column:sessionId;type:text"`
	RedirectURI         string     `gorm:"column:redirectUri;not null;type:text"`
	Scopes              []string   `gorm:"column:scopes;not null;type:json;serializer:json"`
	Resources           []string   `gorm:"column:resources;type:json;serializer:json"`
	CodeChallenge       string     `gorm:"column:codeChallenge;not null;type:text"`
	CodeChallengeMethod string     `gorm:"column:codeChallengeMethod;not null;type:text"`
	ExpiresAt           time.Time  `gorm:"column:expiresAt;not null"`
	CreatedAt           time.Time  `gorm:"column:createdAt;not null"`
	ConsumedAt          *time.Time `gorm:"column:consumedAt"`
}

func (OauthAuthorizationCode) TableName() string { return "oauth_authorization_codes" }

type MuscleGroup struct {
	ID         string   `gorm:"column:id;primaryKey;type:text"`
	LabelRu    string   `gorm:"column:label_ru;not null;type:text"`
	LabelEn    string   `gorm:"column:label_en;not null;type:text"`
	HintRu     *string  `gorm:"column:hint_ru;type:text"`
	SortOrder  int      `gorm:"column:sort_order;not null"`
	GrowthBase *int     `gorm:"column:growth_base"`
	SizeWeight *float64 `gorm:"column:size_weight"`
}

func (MuscleGroup) TableName() string { return "muscle_groups" }

type Equipment struct {
	ID        string `gorm:"column:id;primaryKey;type:text"`
	LabelRu   string `gorm:"column:label_ru;not null;type:text"`
	LabelEn   string `gorm:"column:label_en;not null;type:text"`
	Kind      string `gorm:"column:kind;not null;type:text"`
	SortOrder int    `gorm:"column:sort_order;not null"`
}

func (Equipment) TableName() string { return "equipment" }

type ExerciseCategory struct {
	ID        string `gorm:"column:id;primaryKey;type:text"`
	LabelRu   string `gorm:"column:label_ru;not null;type:text"`
	LabelEn   string `gorm:"column:label_en;not null;type:text"`
	SortOrder int    `gorm:"column:sort_order;not null"`
}

func (ExerciseCategory) TableName() string { return "exercise_categories" }

type ExerciseTarget struct {
	ID      string `gorm:"column:id;primaryKey;type:text"`
	LabelRu string `gorm:"column:label_ru;not null;type:text"`
	LabelEn string `gorm:"column:label_en;not null;type:text"`
}

func (ExerciseTarget) TableName() string { return "exercise_targets" }

type Exercise struct {
	ID                   string  `gorm:"column:id;primaryKey;type:text"`
	DatasetID            *string `gorm:"column:dataset_id;type:text"`
	OwnerID              *string `gorm:"column:owner_id;type:text"`
	NameEn               string  `gorm:"column:name_en;not null;type:text"`
	NameRu               string  `gorm:"column:name_ru;not null;type:text"`
	SearchText           string  `gorm:"column:search_text;not null;type:text"`
	PrimaryMuscleGroupID string  `gorm:"column:primary_muscle_group_id;not null;type:text"`
	EquipmentID          string  `gorm:"column:equipment_id;not null;type:text"`
	CategoryID           string  `gorm:"column:category_id;not null;type:text"`
	TargetID             *string `gorm:"column:target_id;type:text"`
	InstructionsRu       *string `gorm:"column:instructions_ru;type:text"`
	MediaURL             *string `gorm:"column:media_url;type:text"`
	Attribution          *string `gorm:"column:attribution;type:text"`
	IsCustom             bool    `gorm:"column:is_custom;not null"`
	IsActive             bool    `gorm:"column:is_active;not null"`
	CreatedAt            int64   `gorm:"column:created_at;not null"`
	UpdatedAt            int64   `gorm:"column:updated_at;not null"`
}

func (Exercise) TableName() string { return "exercises" }

type ExerciseSecondaryMuscleGroup struct {
	ExerciseID    string `gorm:"column:exercise_id;primaryKey;type:text"`
	MuscleGroupID string `gorm:"column:muscle_group_id;primaryKey;type:text"`
	Position      int    `gorm:"column:position;not null"`
}

func (ExerciseSecondaryMuscleGroup) TableName() string { return "exercise_secondary_muscle_groups" }

type ExerciseAlias struct {
	ID              string  `gorm:"column:id;primaryKey;type:text"`
	ExerciseID      string  `gorm:"column:exercise_id;not null;type:text"`
	Alias           string  `gorm:"column:alias;not null;type:text"`
	NormalizedAlias string  `gorm:"column:normalized_alias;not null;type:text"`
	Locale          string  `gorm:"column:locale;not null;type:text"`
	UserID          *string `gorm:"column:user_id;type:text"`
	Source          string  `gorm:"column:source;not null;type:text"`
}

func (ExerciseAlias) TableName() string { return "exercise_aliases" }

type Workout struct {
	ID        string  `gorm:"column:id;primaryKey;type:text"`
	UserID    string  `gorm:"column:user_id;not null;type:text"`
	Date      string  `gorm:"column:date;not null;type:text"`
	StartTime *string `gorm:"column:start_time;type:text"`
	EndTime   *string `gorm:"column:end_time;type:text"`
	Note      *string `gorm:"column:note;type:text"`
	CreatedAt int64   `gorm:"column:created_at;not null"`
	UpdatedAt int64   `gorm:"column:updated_at;not null"`
	DeletedAt *int64  `gorm:"column:deleted_at"`
	Source    string  `gorm:"column:source;not null"`
}

func (Workout) TableName() string { return "workouts" }

type WorkoutExercise struct {
	ID         string `gorm:"column:id;primaryKey;type:text"`
	WorkoutID  string `gorm:"column:workout_id;not null;type:text"`
	ExerciseID string `gorm:"column:exercise_id;not null;type:text"`
	Position   int    `gorm:"column:position;not null"`
	CreatedAt  int64  `gorm:"column:created_at;not null"`
	UpdatedAt  int64  `gorm:"column:updated_at;not null"`
}

func (WorkoutExercise) TableName() string { return "workout_exercises" }

type SetEntry struct {
	ID         string  `gorm:"column:id;primaryKey;type:text"`
	WorkoutID  string  `gorm:"column:workout_id;not null;type:text"`
	ExerciseID string  `gorm:"column:exercise_id;not null;type:text"`
	Position   int     `gorm:"column:position;not null"`
	WeightKg   float64 `gorm:"column:weight_kg;not null"`
	Reps       int     `gorm:"column:reps;not null"`
	CreatedAt  int64   `gorm:"column:created_at;not null"`
	UpdatedAt  int64   `gorm:"column:updated_at;not null"`
	DeletedAt  *int64  `gorm:"column:deleted_at"`
}

func (SetEntry) TableName() string { return "sets" }

type UserProfile struct {
	UserID      string `gorm:"column:user_id;primaryKey;type:text"`
	Timezone    string `gorm:"column:timezone;not null;type:text"`
	Units       string `gorm:"column:units;not null;type:text"`
	Experience  string `gorm:"column:experience;not null;type:text"`
	Mode        string `gorm:"column:mode;not null;type:text"`
	DaysPerWeek int    `gorm:"column:days_per_week;not null"`
	FocusGroups string `gorm:"column:focus_groups;not null;type:text"`
	CreatedAt   int64  `gorm:"column:created_at;not null"`
	UpdatedAt   int64  `gorm:"column:updated_at;not null"`
}

func (UserProfile) TableName() string { return "user_profiles" }

type IdempotencyKey struct {
	UserID       string `gorm:"column:user_id;primaryKey;type:text"`
	RequestID    string `gorm:"column:request_id;primaryKey;type:text"`
	Tool         string `gorm:"column:tool;not null;type:text"`
	ResponseJSON string `gorm:"column:response_json;not null;type:text"`
	CreatedAt    int64  `gorm:"column:created_at;not null"`
}

func (IdempotencyKey) TableName() string { return "idempotency_keys" }

type PendingAction struct {
	ID          string `gorm:"column:id;primaryKey;type:text"`
	UserID      string `gorm:"column:user_id;not null;type:text"`
	Action      string `gorm:"column:action;not null;type:text"`
	PayloadJSON string `gorm:"column:payload_json;not null;type:text"`
	ExpiresAt   int64  `gorm:"column:expires_at;not null"`
	ConsumedAt  *int64 `gorm:"column:consumed_at"`
}

func (PendingAction) TableName() string { return "pending_actions" }

type McpAudit struct {
	ID            string  `gorm:"column:id;primaryKey;type:text"`
	UserID        string  `gorm:"column:user_id;not null;type:text"`
	ClientID      *string `gorm:"column:client_id;type:text"`
	Tool          string  `gorm:"column:tool;not null;type:text"`
	ArgsJSON      string  `gorm:"column:args_json;not null;type:text"`
	ResultSummary *string `gorm:"column:result_summary;type:text"`
	BeforeJSON    *string `gorm:"column:before_json;type:text"`
	AfterJSON     *string `gorm:"column:after_json;type:text"`
	CreatedAt     int64   `gorm:"column:created_at;not null"`
}

func (McpAudit) TableName() string { return "mcp_audit" }

type UserApproval struct {
	UserID      string  `gorm:"column:user_id;primaryKey;type:text"`
	Status      string  `gorm:"column:status;not null;type:text"`
	RequestedAt int64   `gorm:"column:requested_at;not null"`
	ReviewedAt  *int64  `gorm:"column:reviewed_at"`
	ReviewedBy  *string `gorm:"column:reviewed_by;type:text"`
	Note        *string `gorm:"column:note;type:text"`
}

func (UserApproval) TableName() string { return "user_approval" }

type RateLimit struct {
	Key             string `gorm:"column:key;primaryKey;type:text"`
	Attempts15      int    `gorm:"column:attempts15;not null"`
	Window15Start   int64  `gorm:"column:window15_start;not null"`
	Attempts60      int    `gorm:"column:attempts60;not null"`
	Window60Start   int64  `gorm:"column:window60_start;not null"`
	Attempts1440    int    `gorm:"column:attempts1440;not null"`
	Window1440Start int64  `gorm:"column:window1440_start;not null"`
	BlockedUntil    int64  `gorm:"column:blocked_until;not null"`
	UpdatedAt       int64  `gorm:"column:updated_at;not null"`
}

func (RateLimit) TableName() string { return "rate_limits" }

type AdminAudit struct {
	ID          string  `gorm:"column:id;primaryKey;type:text"`
	ActorUserID *string `gorm:"column:actor_user_id;type:text"`
	Action      string  `gorm:"column:action;not null;type:text"`
	TargetType  string  `gorm:"column:target_type;not null;type:text"`
	TargetID    *string `gorm:"column:target_id;type:text"`
	DetailJSON  *string `gorm:"column:detail_json;type:text"`
	IPAddress   *string `gorm:"column:ip_address;type:text"`
	CreatedAt   int64   `gorm:"column:created_at;not null"`
}

func (AdminAudit) TableName() string { return "admin_audit" }
