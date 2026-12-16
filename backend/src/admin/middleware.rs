use axum::{
    extract::{Request, State},
    http::{header, HeaderValue, StatusCode},
    middleware::Next,
    response::Response,
};
use uuid::Uuid;

use crate::state::AppState;
use super::auth::{jwt_secret, validate_token, Claims, Role};

/// Authentication middleware for admin routes
pub async fn auth_middleware(
    mut req: Request,
    next: Next,
) -> Result<Response, StatusCode> {
    // Get authorization header
    let auth_header = req
        .headers()
        .get(header::AUTHORIZATION)
        .and_then(|h| h.to_str().ok())
        .ok_or(StatusCode::UNAUTHORIZED)?;

    // Extract token from "Bearer <token>"
    let token = auth_header
        .strip_prefix("Bearer ")
        .ok_or(StatusCode::UNAUTHORIZED)?;

    let jwt_secret = jwt_secret().map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;

    // Validate token and extract claims
    let claims = validate_token(token, &jwt_secret)
        .map_err(|e| {
            tracing::warn!("Invalid token: {:?}", e);
            StatusCode::UNAUTHORIZED
        })?;

    require_role(&claims, Role::Admin)?;

    // Store claims in request extensions for use in handlers
    req.extensions_mut().insert(claims);

    Ok(next.run(req).await)
}

pub async fn report_viewer_auth_middleware(
    State(state): State<AppState>,
    mut req: Request,
    next: Next,
) -> Result<Response, StatusCode> {
    let auth_header = req
        .headers()
        .get(header::AUTHORIZATION)
        .and_then(|h| h.to_str().ok())
        .ok_or(StatusCode::UNAUTHORIZED)?;
    let token = auth_header
        .strip_prefix("Bearer ")
        .ok_or(StatusCode::UNAUTHORIZED)?;
    let jwt_secret = jwt_secret().map_err(|_| StatusCode::INTERNAL_SERVER_ERROR)?;
    let claims = validate_token(token, &jwt_secret).map_err(|e| {
        tracing::warn!("Invalid report viewer token: {:?}", e);
        StatusCode::UNAUTHORIZED
    })?;

    require_insights_role(&claims)?;

    if claims.role == Role::ReportViewer {
        let user_id = Uuid::parse_str(&claims.sub).map_err(|_| StatusCode::UNAUTHORIZED)?;
        let user_exists = sqlx::query_scalar::<_, bool>(
            "SELECT EXISTS(SELECT 1 FROM report_viewer_users WHERE id = $1)",
        )
        .bind(user_id)
        .fetch_one(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error validating report viewer: {:?}", e);
            StatusCode::INTERNAL_SERVER_ERROR
        })?;
        if !user_exists {
            return Err(StatusCode::UNAUTHORIZED);
        }
    }

    req.extensions_mut().insert(claims);
    let mut response = next.run(req).await;
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("private, no-store"),
    );
    Ok(response)
}

fn require_role(claims: &Claims, required: Role) -> Result<(), StatusCode> {
    if claims.role == required {
        Ok(())
    } else {
        Err(StatusCode::FORBIDDEN)
    }
}

fn require_insights_role(claims: &Claims) -> Result<(), StatusCode> {
    match claims.role {
        Role::Admin | Role::ReportViewer => Ok(()),
    }
}

/// Extension trait to extract claims from request
pub trait ClaimsExt {
    fn claims(&self) -> Option<&Claims>;
}

impl ClaimsExt for Request {
    fn claims(&self) -> Option<&Claims> {
        self.extensions().get::<Claims>()
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    fn claims(role: Role) -> Claims {
        Claims {
            sub: "user-id".to_string(),
            username: "user".to_string(),
            role,
            exp: 1,
        }
    }

    #[test]
    fn report_viewer_role_is_rejected_by_admin_guard() {
        assert_eq!(
            require_role(&claims(Role::ReportViewer), Role::Admin),
            Err(StatusCode::FORBIDDEN)
        );
    }

    #[test]
    fn admin_role_is_allowed_for_insights() {
        assert_eq!(require_insights_role(&claims(Role::Admin)), Ok(()));
    }

    #[test]
    fn report_viewer_role_is_allowed_for_insights() {
        assert_eq!(require_insights_role(&claims(Role::ReportViewer)), Ok(()));
    }
}
