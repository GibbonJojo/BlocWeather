use axum::http::StatusCode;
use chrono::{Duration, Utc};
use jsonwebtoken::{decode, encode, DecodingKey, EncodingKey, Header, Validation};
use serde::{Deserialize, Serialize};
use sqlx::PgPool;

#[derive(Debug, Clone, Copy, PartialEq, Eq, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum Role {
    Admin,
    ReportViewer,
}

#[derive(Debug, Clone, Serialize, Deserialize)]
pub struct Claims {
    pub sub: String,      // Subject (user ID)
    pub username: String,
    #[serde(default = "default_admin_role")]
    pub role: Role,
    pub exp: i64,         // Expiration time
}

fn default_admin_role() -> Role {
    Role::Admin
}

#[derive(Deserialize)]
pub struct LoginRequest {
    pub username: String,
    pub password: String,
}

#[derive(Serialize)]
pub struct LoginResponse {
    pub token: String,
    pub username: String,
}

/// Generate JWT token for authenticated user
pub fn generate_token(
    user_id: &str,
    username: &str,
    role: Role,
    secret: &str,
) -> Result<String, jsonwebtoken::errors::Error> {
    let expiration = Utc::now()
        .checked_add_signed(Duration::hours(24))
        .expect("valid timestamp")
        .timestamp();

    let claims = Claims {
        sub: user_id.to_owned(),
        username: username.to_owned(),
        role,
        exp: expiration,
    };

    encode(
        &Header::default(),
        &claims,
        &EncodingKey::from_secret(secret.as_bytes()),
    )
}

/// Validate JWT token and extract claims
pub fn validate_token(token: &str, secret: &str) -> Result<Claims, jsonwebtoken::errors::Error> {
    let token_data = decode::<Claims>(
        token,
        &DecodingKey::from_secret(secret.as_bytes()),
        &Validation::default(),
    )?;

    Ok(token_data.claims)
}

#[derive(sqlx::FromRow)]
struct AdminUserRow {
    id: uuid::Uuid,
    username: String,
    password_hash: String,
}

#[derive(sqlx::FromRow)]
struct ReportViewerRow {
    id: uuid::Uuid,
    username: String,
    password_hash: String,
}

/// Verify user credentials against database
pub async fn verify_credentials(
    db: &PgPool,
    username: &str,
    password: &str,
) -> Result<(String, String), (StatusCode, String)> {
    // Fetch user from database
    let user = sqlx::query_as::<_, AdminUserRow>(
        "SELECT id, username, password_hash FROM admin_users WHERE username = $1"
    )
    .bind(username)
    .fetch_optional(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?
    .ok_or_else(|| (StatusCode::UNAUTHORIZED, "Invalid credentials".to_string()))?;

    // Verify password using argon2
    let parsed_hash = argon2::PasswordHash::new(&user.password_hash)
        .map_err(|_| (StatusCode::INTERNAL_SERVER_ERROR, "Password hash error".to_string()))?;

    argon2::PasswordVerifier::verify_password(
        &argon2::Argon2::default(),
        password.as_bytes(),
        &parsed_hash,
    )
    .map_err(|_| (StatusCode::UNAUTHORIZED, "Invalid credentials".to_string()))?;

    // Update last login timestamp
    sqlx::query("UPDATE admin_users SET last_login_at = NOW() WHERE id = $1")
        .bind(user.id)
        .execute(db)
        .await
        .ok(); // Ignore errors for last_login update

    Ok((user.id.to_string(), user.username))
}

pub async fn verify_report_viewer_credentials(
    db: &PgPool,
    username: &str,
    password: &str,
) -> Result<(String, String), (StatusCode, String)> {
    let user = sqlx::query_as::<_, ReportViewerRow>(
        "SELECT id, username, password_hash FROM report_viewer_users WHERE username = $1",
    )
    .bind(username)
    .fetch_optional(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error while checking report viewer credentials: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?
    .ok_or_else(|| (StatusCode::UNAUTHORIZED, "Invalid credentials".to_string()))?;

    let parsed_hash = argon2::PasswordHash::new(&user.password_hash)
        .map_err(|_| (StatusCode::INTERNAL_SERVER_ERROR, "Password hash error".to_string()))?;
    argon2::PasswordVerifier::verify_password(
        &argon2::Argon2::default(),
        password.as_bytes(),
        &parsed_hash,
    )
    .map_err(|_| (StatusCode::UNAUTHORIZED, "Invalid credentials".to_string()))?;

    sqlx::query("UPDATE report_viewer_users SET last_login_at = NOW() WHERE id = $1")
        .bind(user.id)
        .execute(db)
        .await
        .map_err(|e| {
            tracing::error!("Database error updating report viewer login: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    Ok((user.id.to_string(), user.username))
}

pub fn jwt_secret() -> Result<String, (StatusCode, String)> {
    std::env::var("JWT_SECRET").map_err(|_| {
        tracing::error!("JWT_SECRET is not configured");
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Authentication is not configured".to_string(),
        )
    })
}

/// Hash password using argon2
pub fn hash_password(password: &str) -> Result<String, argon2::password_hash::Error> {
    use argon2::{
        password_hash::{rand_core::OsRng, PasswordHasher, SaltString},
        Argon2,
    };

    let salt = SaltString::generate(&mut OsRng);
    let argon2 = Argon2::default();
    let password_hash = argon2.hash_password(password.as_bytes(), &salt)?;

    Ok(password_hash.to_string())
}
