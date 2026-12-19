use axum::{
    body::Body,
    extract::{Path, State},
    http::{header, HeaderValue, StatusCode},
    response::{Html, IntoResponse, Json, Response},
};
use chrono::{DateTime, Utc};
use serde::{Deserialize, Serialize};
use sqlx::Row;
use crate::state::AppState;
use uuid::Uuid;

use super::auth::{
    generate_token, hash_password, jwt_secret, verify_credentials,
    verify_report_viewer_credentials, LoginRequest, LoginResponse, Role,
};

// ==================== Authentication ====================

pub async fn login_handler(
    State(state): State<AppState>,
    Json(req): Json<LoginRequest>,
) -> Result<Json<LoginResponse>, (StatusCode, String)> {
    let db = &state.db;
    let (user_id, username) = verify_credentials(db, &req.username, &req.password).await?;
    let jwt_secret = jwt_secret()?;

    let token = generate_token(&user_id, &username, Role::Admin, &jwt_secret)
        .map_err(|e| {
            tracing::error!("Token generation error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Token generation failed".to_string())
        })?;

    Ok(Json(LoginResponse { token, username }))
}

pub async fn report_viewer_login_handler(
    State(state): State<AppState>,
    Json(req): Json<LoginRequest>,
) -> Result<Json<LoginResponse>, (StatusCode, String)> {
    let (user_id, username) =
        verify_report_viewer_credentials(&state.db, &req.username, &req.password).await?;
    let jwt_secret = jwt_secret()?;
    let token = generate_token(&user_id, &username, Role::ReportViewer, &jwt_secret).map_err(|e| {
        tracing::error!("Report viewer token generation error: {:?}", e);
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Token generation failed".to_string(),
        )
    })?;
    Ok(Json(LoginResponse { token, username }))
}

#[derive(Debug, Serialize, sqlx::FromRow)]
pub struct ReportViewer {
    pub id: Uuid,
    pub username: String,
    pub created_at: DateTime<Utc>,
    pub last_login_at: Option<DateTime<Utc>>,
}

#[derive(Deserialize)]
pub struct CreateReportViewerRequest {
    pub username: String,
    pub password: String,
}

pub async fn list_report_viewers_handler(
    State(state): State<AppState>,
) -> Result<Json<Vec<ReportViewer>>, (StatusCode, String)> {
    let viewers = sqlx::query_as::<_, ReportViewer>(
        "SELECT id, username, created_at, last_login_at FROM report_viewer_users ORDER BY created_at DESC",
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error listing report viewers: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;
    Ok(Json(viewers))
}

pub async fn create_report_viewer_handler(
    State(state): State<AppState>,
    Json(req): Json<CreateReportViewerRequest>,
) -> Result<(StatusCode, Json<ReportViewer>), (StatusCode, String)> {
    let username = req.username.trim();
    if !(3..=100).contains(&username.len()) {
        return Err((
            StatusCode::BAD_REQUEST,
            "Username must be between 3 and 100 characters".to_string(),
        ));
    }
    if !(12..=128).contains(&req.password.len()) {
        return Err((
            StatusCode::BAD_REQUEST,
            "Password must be between 12 and 128 characters".to_string(),
        ));
    }
    let password_hash = hash_password(&req.password).map_err(|e| {
        tracing::error!("Failed to hash report viewer password: {:?}", e);
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Could not create report viewer".to_string(),
        )
    })?;

    let viewer = sqlx::query_as::<_, ReportViewer>(
        r#"
        INSERT INTO report_viewer_users (username, password_hash)
        VALUES ($1, $2)
        RETURNING id, username, created_at, last_login_at
        "#,
    )
    .bind(username)
    .bind(password_hash)
    .fetch_one(&state.db)
    .await
    .map_err(|e| {
        if let sqlx::Error::Database(db_error) = &e {
            if db_error.code().as_deref() == Some("23505") {
                return (
                    StatusCode::CONFLICT,
                    "A report viewer with that username already exists".to_string(),
                );
            }
        }
        tracing::error!("Database error creating report viewer: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;
    Ok((StatusCode::CREATED, Json(viewer)))
}

pub async fn delete_report_viewer_handler(
    State(state): State<AppState>,
    Path(viewer_id): Path<Uuid>,
) -> Result<StatusCode, (StatusCode, String)> {
    let result = sqlx::query("DELETE FROM report_viewer_users WHERE id = $1")
        .bind(viewer_id)
        .execute(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error deleting report viewer: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;
    if result.rows_affected() == 0 {
        return Err((StatusCode::NOT_FOUND, "Report viewer not found".to_string()));
    }
    Ok(StatusCode::NO_CONTENT)
}

// ==================== Spots CRUD ====================

#[derive(Deserialize)]
pub struct CreateSpotRequest {
    pub name: String,
    pub latitude: f64,
    pub longitude: f64,
    pub country_id: Uuid,
    pub subregion_id: Option<Uuid>,
    pub description: Option<String>,
    pub elevation_meters: Option<i32>,
    pub rock_type: Option<String>,
    pub exposure: Option<String>,
    pub climbing_types: Option<Vec<String>>,
}

#[derive(Deserialize)]
pub struct UpdateSpotRequest {
    pub name: Option<String>,
    pub latitude: Option<f64>,
    pub longitude: Option<f64>,
    pub country_id: Option<Uuid>,
    pub subregion_id: Option<Uuid>,
    pub description: Option<String>,
    pub elevation_meters: Option<i32>,
    pub rock_type: Option<String>,
    pub exposure: Option<String>,
    pub climbing_types: Option<Vec<String>>,
}

#[derive(Serialize, sqlx::FromRow)]
pub struct SpotResponse {
    pub id: Uuid,
    pub name: String,
    pub slug: String,
    pub latitude: f64,
    pub longitude: f64,
    pub country_id: Uuid,
    pub subregion_id: Option<Uuid>,
    pub description: Option<String>,
    pub elevation_meters: Option<i32>,
    pub rock_type: Option<String>,
    pub exposure: Option<String>,
    pub climbing_types: Vec<String>,
}

pub async fn create_spot_handler(
    State(state): State<AppState>,
    Json(req): Json<CreateSpotRequest>,
) -> Result<Json<SpotResponse>, (StatusCode, String)> {
    let db = &state.db;

    let rock_type = req.rock_type.as_deref().unwrap_or("unknown");
    let exposure = req.exposure.as_deref().unwrap_or("varied");
    let slug = crate::unique_spot_slug(db, &crate::slugify_name(&req.name)).await?;

    let row = sqlx::query(
        r#"
        INSERT INTO spots (
            name, slug, location, latitude, longitude, country_id, subregion_id,
            description, elevation_meters, rock_type, exposure, climbing_types
        )
        VALUES ($1, $2, ST_SetSRID(ST_MakePoint($4, $3), 4326)::geography, $3, $4, $5, $6, $7, $8, $9::rock_type, $10::exposure_type, $11)
        RETURNING id, name, slug, latitude, longitude, country_id, subregion_id,
                  description, elevation_meters,
                  rock_type::text as rock_type,
                  exposure::text as exposure, climbing_types
        "#
    )
    .bind(&req.name)
    .bind(&slug)
    .bind(req.latitude)
    .bind(req.longitude)
    .bind(req.country_id)
    .bind(req.subregion_id)
    .bind(&req.description)
    .bind(req.elevation_meters)
    .bind(rock_type)
    .bind(exposure)
    .bind(&req.climbing_types.unwrap_or_default())
    .fetch_one(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, format!("Database error: {}", e))
    })?;

    Ok(Json(SpotResponse {
        id: row.get("id"),
        name: row.get("name"),
        slug: row.get("slug"),
        latitude: row.get("latitude"),
        longitude: row.get("longitude"),
        country_id: row.get("country_id"),
        subregion_id: row.get("subregion_id"),
        description: row.get("description"),
        elevation_meters: row.get("elevation_meters"),
        rock_type: row.get("rock_type"),
        exposure: row.get("exposure"),
        climbing_types: row.get("climbing_types"),
    }))
}

pub async fn update_spot_handler(
    State(state): State<AppState>,
    Path(spot_id): Path<Uuid>,
    Json(req): Json<UpdateSpotRequest>,
) -> Result<Json<SpotResponse>, (StatusCode, String)> {
    let db = &state.db;

    let existing = sqlx::query_as::<_, SpotResponse>(
        r#"
        SELECT id, name, slug, latitude, longitude, country_id, subregion_id,
               description, elevation_meters,
               rock_type::text as rock_type,
               exposure::text as exposure, climbing_types
        FROM spots
        WHERE id = $1
        "#
    )
    .bind(spot_id)
    .fetch_optional(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?
    .ok_or_else(|| (StatusCode::NOT_FOUND, "Spot not found".to_string()))?;

    let name = req.name.unwrap_or(existing.name);
    let latitude = req.latitude.unwrap_or(existing.latitude);
    let longitude = req.longitude.unwrap_or(existing.longitude);
    let country_id = req.country_id.unwrap_or(existing.country_id);
    let subregion_id = req.subregion_id.or(existing.subregion_id);
    let description = req.description.or(existing.description);
    let elevation_meters = req.elevation_meters.or(existing.elevation_meters);
    let rock_type = req.rock_type.or(existing.rock_type).unwrap_or_else(|| "unknown".to_string());
    let exposure = req.exposure.or(existing.exposure).unwrap_or_else(|| "varied".to_string());
    let climbing_types = req.climbing_types.unwrap_or(existing.climbing_types);

    let row = sqlx::query(
        r#"
        UPDATE spots
        SET name = $1,
            location = ST_SetSRID(ST_MakePoint($3, $2), 4326)::geography,
            latitude = $2, longitude = $3, country_id = $4,
            subregion_id = $5, description = $6, elevation_meters = $7,
            rock_type = $8::rock_type, exposure = $9::exposure_type,
            climbing_types = $10,
            updated_at = NOW()
        WHERE id = $11
        RETURNING id, name, slug, latitude, longitude, country_id, subregion_id,
                  description, elevation_meters,
                  rock_type::text as rock_type,
                  exposure::text as exposure, climbing_types
        "#
    )
    .bind(&name)
    .bind(latitude)
    .bind(longitude)
    .bind(country_id)
    .bind(subregion_id)
    .bind(&description)
    .bind(elevation_meters)
    .bind(&rock_type)
    .bind(&exposure)
    .bind(&climbing_types)
    .bind(spot_id)
    .fetch_one(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(SpotResponse {
        id: row.get("id"),
        name: row.get("name"),
        slug: row.get("slug"),
        latitude: row.get("latitude"),
        longitude: row.get("longitude"),
        country_id: row.get("country_id"),
        subregion_id: row.get("subregion_id"),
        description: row.get("description"),
        elevation_meters: row.get("elevation_meters"),
        rock_type: row.get("rock_type"),
        exposure: row.get("exposure"),
        climbing_types: row.get("climbing_types"),
    }))
}

pub async fn delete_spot_handler(
    State(state): State<AppState>,
    Path(spot_id): Path<Uuid>,
) -> Result<StatusCode, (StatusCode, String)> {
    let db = &state.db;
    let result = sqlx::query("DELETE FROM spots WHERE id = $1")
        .bind(spot_id)
        .execute(db)
        .await
        .map_err(|e| {
            tracing::error!("Database error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    if result.rows_affected() == 0 {
        return Err((StatusCode::NOT_FOUND, "Spot not found".to_string()));
    }

    Ok(StatusCode::NO_CONTENT)
}

#[derive(Serialize, sqlx::FromRow)]
pub struct AdminSpotItem {
    pub id: Uuid,
    pub name: String,
    pub slug: String,
    pub latitude: f64,
    pub longitude: f64,
    pub country_id: Uuid,
    pub country_name: String,
    pub subregion_id: Option<Uuid>,
    pub subregion_name: Option<String>,
    pub rock_type: Option<String>,
    pub exposure: Option<String>,
    pub elevation_meters: Option<i32>,
    pub description: Option<String>,
    pub climbing_types: Vec<String>,
}

pub async fn list_spots_admin_handler(
    State(state): State<AppState>,
) -> Result<Json<Vec<AdminSpotItem>>, (StatusCode, String)> {
    let spots = sqlx::query_as::<_, AdminSpotItem>(
        r#"
        SELECT
            s.id, s.name, s.slug, s.latitude, s.longitude,
            c.id AS country_id, c.name AS country_name,
            sr.id AS subregion_id, sr.name AS subregion_name,
            s.rock_type::text AS rock_type,
            s.exposure::text AS exposure,
            s.elevation_meters, s.description, s.climbing_types
        FROM spots s
        JOIN countries c ON s.country_id = c.id
        LEFT JOIN subregions sr ON s.subregion_id = sr.id
        ORDER BY c.name, s.name
        "#
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(spots))
}

#[derive(Serialize, sqlx::FromRow)]
struct LocationCountryExport {
    id: Uuid,
    name: String,
    code: String,
    slug: String,
    created_at: DateTime<Utc>,
}

#[derive(Serialize, sqlx::FromRow)]
struct LocationRegionExport {
    id: Uuid,
    name: String,
    country_id: Uuid,
    slug: String,
    created_at: DateTime<Utc>,
}

#[derive(Serialize, sqlx::FromRow)]
struct LocationCragExport {
    id: Uuid,
    name: String,
    slug: String,
    latitude: f64,
    longitude: f64,
    country_id: Uuid,
    subregion_id: Option<Uuid>,
    description: Option<String>,
    elevation_meters: Option<i32>,
    rock_type: Option<String>,
    exposure: Option<String>,
    climbing_types: Vec<String>,
    created_at: DateTime<Utc>,
    updated_at: DateTime<Utc>,
}

pub async fn export_locations_handler(
    State(state): State<AppState>,
) -> Result<Json<serde_json::Value>, (StatusCode, String)> {
    let countries = sqlx::query_as::<_, LocationCountryExport>(
        "SELECT id, name, code::text AS code, slug, created_at FROM countries ORDER BY name",
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error exporting countries: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Could not export countries".to_string())
    })?;
    let regions = sqlx::query_as::<_, LocationRegionExport>(
        "SELECT id, name, country_id, slug, created_at FROM subregions ORDER BY name",
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error exporting regions: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Could not export regions".to_string())
    })?;
    let crags = sqlx::query_as::<_, LocationCragExport>(
        r#"
        SELECT
            id, name, slug, latitude, longitude, country_id, subregion_id,
            description, elevation_meters, rock_type::text AS rock_type,
            exposure::text AS exposure, climbing_types, created_at, updated_at
        FROM spots
        ORDER BY name
        "#,
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error exporting crags: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Could not export crags".to_string())
    })?;

    Ok(Json(serde_json::json!({
        "format": "blocweather-location-data",
        "version": 1,
        "exported_at": Utc::now(),
        "countries": countries,
        "regions": regions,
        "crags": crags,
    })))
}

pub async fn export_database_handler() -> Result<Response, (StatusCode, String)> {
    let database_url = std::env::var("DATABASE_URL").map_err(|error| {
        tracing::error!("DATABASE_URL is unavailable for database export: {:?}", error);
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Database backup is not configured".to_string(),
        )
    })?;
    let output = tokio::process::Command::new("pg_dump")
        .args(["--format=custom", "--no-owner", "--no-privileges", "--dbname"])
        .arg(database_url)
        .output()
        .await
        .map_err(|error| {
            tracing::error!("Could not start pg_dump: {:?}", error);
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                "Could not start database backup".to_string(),
            )
        })?;

    if !output.status.success() {
        tracing::error!(
            "pg_dump failed with {}: {}",
            output.status,
            String::from_utf8_lossy(&output.stderr)
        );
        return Err((
            StatusCode::INTERNAL_SERVER_ERROR,
            "Database backup failed".to_string(),
        ));
    }

    let filename = format!("blocweather-database-{}.dump", Utc::now().format("%Y-%m-%d"));
    let mut response = Response::new(Body::from(output.stdout));
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("application/octet-stream"),
    );
    response.headers_mut().insert(
        header::CONTENT_DISPOSITION,
        HeaderValue::from_str(&format!("attachment; filename=\"{filename}\""))
            .expect("generated filename contains only safe characters"),
    );
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("private, no-store"),
    );
    Ok(response)
}

#[derive(Serialize, sqlx::FromRow)]
struct WeatherExportRow {
    timestamp: DateTime<Utc>,
    temperature_c: f32,
    dewpoint_c: Option<f32>,
    humidity_percent: i32,
    precipitation_mm: f32,
    cloud_cover_percent: i32,
    wind_speed_kmh: f32,
    wind_direction_degrees: Option<i32>,
    solar_radiation_wm2: Option<f32>,
    sunshine_duration_s: Option<f32>,
    pressure_hpa: Option<f32>,
    is_forecast: bool,
    fetched_at: DateTime<Utc>,
    rock_surface_temp_min_c: Option<f32>,
    rock_surface_temp_max_c: Option<f32>,
    min_saturation: Option<f32>,
    mean_saturation: Option<f32>,
    max_saturation: Option<f32>,
    calculated_at: Option<DateTime<Utc>>,
}

fn csv_row(values: impl IntoIterator<Item = String>) -> String {
    let mut row = values
        .into_iter()
        .map(|value| format!("\"{}\"", value.replace('"', "\"\"")))
        .collect::<Vec<_>>()
        .join(",");
    row.push_str("\r\n");
    row
}

fn optional_csv<T: std::fmt::Display>(value: Option<T>) -> String {
    value.map(|item| item.to_string()).unwrap_or_default()
}

pub async fn export_spot_weather_handler(
    State(state): State<AppState>,
    Path(spot_id): Path<Uuid>,
) -> Result<Response, (StatusCode, String)> {
    let exists = sqlx::query_scalar::<_, bool>("SELECT EXISTS(SELECT 1 FROM spots WHERE id = $1)")
        .bind(spot_id)
        .fetch_one(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error checking spot for weather export: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Could not export weather".to_string())
        })?;
    if !exists {
        return Err((StatusCode::NOT_FOUND, "Crag not found".to_string()));
    }

    let rows = sqlx::query_as::<_, WeatherExportRow>(
        r#"
        SELECT
            wd.timestamp, wd.temperature_c, wd.dewpoint_c, wd.humidity_percent,
            wd.precipitation_mm, wd.cloud_cover_percent, wd.wind_speed_kmh,
            wd.wind_direction_degrees, wd.solar_radiation_wm2, wd.sunshine_duration_s,
            wd.pressure_hpa, wd.is_forecast, wd.fetched_at,
            cc.rock_surface_temp_min_c, cc.rock_surface_temp_max_c,
            cc.min_saturation, cc.mean_saturation, cc.max_saturation, cc.calculated_at
        FROM weather_data wd
        LEFT JOIN climbing_conditions cc
            ON cc.spot_id = wd.spot_id AND cc.timestamp = wd.timestamp
        WHERE wd.spot_id = $1
        ORDER BY wd.timestamp
        "#,
    )
    .bind(spot_id)
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error exporting weather for {}: {:?}", spot_id, e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Could not export weather".to_string())
    })?;

    let mut csv = String::from(
        "timestamp,temperature_c,dewpoint_c,humidity_percent,precipitation_mm,cloud_cover_percent,wind_speed_kmh,wind_direction_degrees,solar_radiation_wm2,sunshine_duration_s,pressure_hpa,is_forecast,fetched_at,rock_surface_temp_min_c,rock_surface_temp_max_c,min_saturation,mean_saturation,max_saturation,calculated_at\r\n",
    );
    for row in rows {
        csv.push_str(&csv_row([
            row.timestamp.to_rfc3339(),
            row.temperature_c.to_string(),
            optional_csv(row.dewpoint_c),
            row.humidity_percent.to_string(),
            row.precipitation_mm.to_string(),
            row.cloud_cover_percent.to_string(),
            row.wind_speed_kmh.to_string(),
            optional_csv(row.wind_direction_degrees),
            optional_csv(row.solar_radiation_wm2),
            optional_csv(row.sunshine_duration_s),
            optional_csv(row.pressure_hpa),
            row.is_forecast.to_string(),
            row.fetched_at.to_rfc3339(),
            optional_csv(row.rock_surface_temp_min_c),
            optional_csv(row.rock_surface_temp_max_c),
            optional_csv(row.min_saturation),
            optional_csv(row.mean_saturation),
            optional_csv(row.max_saturation),
            row.calculated_at.map(|value| value.to_rfc3339()).unwrap_or_default(),
        ]));
    }

    let mut response = csv.into_response();
    response.headers_mut().insert(
        header::CONTENT_TYPE,
        HeaderValue::from_static("text/csv; charset=utf-8"),
    );
    response.headers_mut().insert(
        header::CONTENT_DISPOSITION,
        HeaderValue::from_str(&format!(
            "attachment; filename=\"blocweather-weather-{spot_id}.csv\""
        ))
        .expect("UUID is safe in a content-disposition filename"),
    );
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("private, no-store"),
    );
    Ok(response)
}

// ==================== Countries CRUD ====================

#[derive(Deserialize)]
pub struct CreateCountryRequest {
    pub name: String,
    pub code: String,
}

#[derive(Deserialize)]
pub struct UpdateCountryRequest {
    pub name: Option<String>,
    pub code: Option<String>,
}

#[derive(Serialize, sqlx::FromRow)]
pub struct CountryResponse {
    pub id: Uuid,
    pub name: String,
    pub code: String,
}

pub async fn create_country_handler(
    State(state): State<AppState>,
    Json(req): Json<CreateCountryRequest>,
) -> Result<Json<CountryResponse>, (StatusCode, String)> {
    let db = &state.db;
    let country = sqlx::query_as::<_, CountryResponse>(
        "INSERT INTO countries (name, code, slug) VALUES ($1, $2, slugify($1)) RETURNING id, name, code"
    )
    .bind(&req.name)
    .bind(&req.code)
    .fetch_one(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(country))
}

pub async fn update_country_handler(
    State(state): State<AppState>,
    Path(country_id): Path<Uuid>,
    Json(req): Json<UpdateCountryRequest>,
) -> Result<Json<CountryResponse>, (StatusCode, String)> {
    let db = &state.db;

    let existing = sqlx::query_as::<_, CountryResponse>(
        "SELECT id, name, code FROM countries WHERE id = $1"
    )
    .bind(country_id)
    .fetch_optional(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?
    .ok_or_else(|| (StatusCode::NOT_FOUND, "Country not found".to_string()))?;

    let name = req.name.unwrap_or(existing.name);
    let code = req.code.unwrap_or(existing.code);

    let row = sqlx::query_as::<_, CountryResponse>(
        "UPDATE countries SET name = $1, code = $2, slug = slugify($1) WHERE id = $3 RETURNING id, name, code"
    )
    .bind(&name)
    .bind(&code)
    .bind(country_id)
    .fetch_one(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(row))
}

pub async fn delete_country_handler(
    State(state): State<AppState>,
    Path(country_id): Path<Uuid>,
) -> Result<StatusCode, (StatusCode, String)> {
    let db = &state.db;
    let result = sqlx::query("DELETE FROM countries WHERE id = $1")
        .bind(country_id)
        .execute(db)
        .await
        .map_err(|e| {
            tracing::error!("Database error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    if result.rows_affected() == 0 {
        return Err((StatusCode::NOT_FOUND, "Country not found".to_string()));
    }

    Ok(StatusCode::NO_CONTENT)
}

// ==================== Subregions CRUD ====================

#[derive(Deserialize)]
pub struct CreateSubregionRequest {
    pub name: String,
    pub country_id: Uuid,
}

#[derive(Deserialize)]
pub struct UpdateSubregionRequest {
    pub name: Option<String>,
}

#[derive(Serialize, sqlx::FromRow)]
pub struct SubregionResponse {
    pub id: Uuid,
    pub name: String,
    pub country_id: Uuid,
}

pub async fn create_subregion_handler(
    State(state): State<AppState>,
    Json(req): Json<CreateSubregionRequest>,
) -> Result<Json<SubregionResponse>, (StatusCode, String)> {
    let db = &state.db;
    let subregion = sqlx::query_as::<_, SubregionResponse>(
        "INSERT INTO subregions (name, country_id, slug) VALUES ($1, $2, slugify($1)) RETURNING id, name, country_id"
    )
    .bind(&req.name)
    .bind(req.country_id)
    .fetch_one(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(subregion))
}

pub async fn update_subregion_handler(
    State(state): State<AppState>,
    Path(subregion_id): Path<Uuid>,
    Json(req): Json<UpdateSubregionRequest>,
) -> Result<Json<SubregionResponse>, (StatusCode, String)> {
    let db = &state.db;

    let existing = sqlx::query_as::<_, SubregionResponse>(
        "SELECT id, name, country_id FROM subregions WHERE id = $1"
    )
    .bind(subregion_id)
    .fetch_optional(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?
    .ok_or_else(|| (StatusCode::NOT_FOUND, "Subregion not found".to_string()))?;

    let name = req.name.unwrap_or(existing.name);

    let row = sqlx::query_as::<_, SubregionResponse>(
        "UPDATE subregions SET name = $1, slug = slugify($1) WHERE id = $2 RETURNING id, name, country_id"
    )
    .bind(&name)
    .bind(subregion_id)
    .fetch_one(db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(row))
}

pub async fn delete_subregion_handler(
    State(state): State<AppState>,
    Path(subregion_id): Path<Uuid>,
) -> Result<StatusCode, (StatusCode, String)> {
    let db = &state.db;
    let result = sqlx::query("DELETE FROM subregions WHERE id = $1")
        .bind(subregion_id)
        .execute(db)
        .await
        .map_err(|e| {
            tracing::error!("Database error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    if result.rows_affected() == 0 {
        return Err((StatusCode::NOT_FOUND, "Subregion not found".to_string()));
    }

    Ok(StatusCode::NO_CONTENT)
}

#[derive(Serialize, sqlx::FromRow)]
pub struct AdminSubregionItem {
    pub id: Uuid,
    pub name: String,
    pub country_id: Uuid,
    pub country_name: String,
    pub spot_count: i64,
}

pub async fn list_subregions_admin_handler(
    State(state): State<AppState>,
) -> Result<Json<Vec<AdminSubregionItem>>, (StatusCode, String)> {
    let subs = sqlx::query_as::<_, AdminSubregionItem>(
        r#"
        SELECT
            sr.id, sr.name,
            c.id AS country_id, c.name AS country_name,
            COUNT(s.id) AS spot_count
        FROM subregions sr
        JOIN countries c ON sr.country_id = c.id
        LEFT JOIN spots s ON s.subregion_id = sr.id
        GROUP BY sr.id, sr.name, c.id, c.name
        ORDER BY c.name, sr.name
        "#
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(subs))
}

// ==================== Reports ====================

#[derive(Serialize, sqlx::FromRow)]
pub struct AdminReport {
    pub id: Uuid,
    pub spot_id: Uuid,
    pub spot_name: String,
    pub observed_at: DateTime<Utc>,
    pub status: String,
    pub comment: Option<String>,
    pub reported_at: DateTime<Utc>,
    pub calc_min_saturation: Option<f32>,
    pub calc_mean_saturation: Option<f32>,
    pub calc_max_saturation: Option<f32>,
}

pub async fn list_reports_handler(
    State(state): State<AppState>,
) -> Result<Json<Vec<AdminReport>>, (StatusCode, String)> {
    let reports = sqlx::query_as::<_, AdminReport>(
        r#"
        SELECT
            cr.id, cr.spot_id,
            s.name AS spot_name,
            cr.observed_at, cr.status, cr.comment, cr.reported_at,
            cc.min_saturation AS calc_min_saturation,
            cc.mean_saturation AS calc_mean_saturation,
            cc.max_saturation AS calc_max_saturation
        FROM condition_reports cr
        JOIN spots s ON cr.spot_id = s.id
        LEFT JOIN climbing_conditions cc
            ON cc.spot_id = cr.spot_id
            AND cc.timestamp = date_trunc('hour', cr.observed_at)
        ORDER BY cr.reported_at DESC
        "#
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(reports))
}

pub async fn climbcompare_report_handler(
    State(_state): State<AppState>,
) -> Result<Response, (StatusCode, String)> {
    read_climbcompare_report(climbcompare_report_path(false), "ClimbCompare report").await
}

pub async fn climbcompare_history_report_handler(
    State(_state): State<AppState>,
) -> Result<Response, (StatusCode, String)> {
    read_climbcompare_report(climbcompare_report_path(true), "ClimbCompare history report").await
}

fn climbcompare_report_path(history: bool) -> std::path::PathBuf {
    let variable = if history {
        "CLIMBCOMPARE_HISTORY_REPORT_PATH"
    } else {
        "CLIMBCOMPARE_REPORT_PATH"
    };
    if let Some(path) = std::env::var_os(variable) {
        return path.into();
    }

    let latest = std::env::var_os("CLIMBCOMPARE_REPORT_PATH")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("../compare_data/report.html"));
    if history {
        latest
            .parent()
            .unwrap_or_else(|| std::path::Path::new("."))
            .join("history-report.html")
    } else {
        latest
    }
}

async fn read_climbcompare_report(
    path: std::path::PathBuf,
    report_name: &str,
) -> Result<Response, (StatusCode, String)> {
    let report = tokio::fs::read_to_string(&path).await.map_err(|e| {
        if e.kind() == std::io::ErrorKind::NotFound {
            return (
                StatusCode::NOT_FOUND,
                format!("{report_name} has not been generated yet"),
            );
        }
        tracing::error!("Failed to read ClimbCompare report at {:?}: {:?}", path, e);
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Could not read ClimbCompare report".to_string(),
        )
    })?;
    let mut response = Html(report).into_response();
    response.headers_mut().insert(
        header::CACHE_CONTROL,
        HeaderValue::from_static("private, no-store"),
    );
    Ok(response)
}

#[derive(Serialize)]
#[serde(rename_all = "snake_case")]
pub enum HealthStatus {
    Green,
    Yellow,
    Red,
    Unknown,
}

#[derive(Serialize)]
pub struct HealthRun {
    pub succeeded: bool,
    pub recorded_at: DateTime<Utc>,
    pub error: Option<String>,
}

#[derive(Serialize)]
pub struct ComponentHealth {
    pub status: HealthStatus,
    pub runs: Vec<HealthRun>,
}

#[derive(Serialize)]
pub struct SpotHealth {
    pub spot_id: Uuid,
    pub spot_name: String,
    pub weather_fetch: ComponentHealth,
    pub wetness_calculation: ComponentHealth,
}

#[derive(Serialize)]
pub struct AdminHealth {
    pub climbcompare_fetch: ComponentHealth,
    pub climbcompare_services: Vec<ClimbCompareServiceRun>,
    pub crags: Vec<SpotHealth>,
}

#[derive(Serialize)]
pub struct ClimbCompareServiceRun {
    pub service: String,
    pub saved: u64,
    pub skipped: u64,
    pub errors: u64,
    pub recorded_at: DateTime<Utc>,
}

#[derive(sqlx::FromRow)]
struct SpotHealthRow {
    spot_id: Uuid,
    component: String,
    succeeded: bool,
    recorded_at: DateTime<Utc>,
    error: Option<String>,
}

fn health_status(runs: &[HealthRun]) -> HealthStatus {
    if runs.is_empty() {
        return HealthStatus::Unknown;
    }
    if runs.len() >= 3 && runs.iter().take(3).all(|run| !run.succeeded) {
        return HealthStatus::Red;
    }
    if runs.iter().take(5).any(|run| !run.succeeded) {
        return HealthStatus::Yellow;
    }
    HealthStatus::Green
}

#[cfg(test)]
mod health_tests {
    use super::*;

    fn runs(successes: &[bool]) -> Vec<HealthRun> {
        successes
            .iter()
            .map(|&succeeded| HealthRun {
                succeeded,
                recorded_at: Utc::now(),
                error: None,
            })
            .collect()
    }

    #[test]
    fn health_is_unknown_without_run_history() {
        assert!(matches!(health_status(&[]), HealthStatus::Unknown));
    }

    #[test]
    fn any_failure_in_five_runs_is_yellow() {
        assert!(matches!(
            health_status(&runs(&[true, true, false, true, true])),
            HealthStatus::Yellow
        ));
    }

    #[test]
    fn three_most_recent_failures_are_red() {
        assert!(matches!(
            health_status(&runs(&[false, false, false, true, true])),
            HealthStatus::Red
        ));
    }

    #[test]
    fn five_recent_successes_are_green() {
        assert!(matches!(
            health_status(&runs(&[true, true, true, true, true])),
            HealthStatus::Green
        ));
    }
}

fn component_health(runs: Vec<HealthRun>) -> ComponentHealth {
    let runs = runs.into_iter().take(5).collect::<Vec<_>>();
    ComponentHealth {
        status: health_status(&runs),
        runs,
    }
}

fn read_climbcompare_health(
    path: &std::path::Path,
) -> Result<ComponentHealth, (StatusCode, String)> {
    let contents = match std::fs::read_to_string(path) {
        Ok(contents) => contents,
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            return Ok(component_health(Vec::new()));
        }
        Err(e) => {
            tracing::error!("Failed to read ClimbCompare health log {:?}: {:?}", path, e);
            return Err((
                StatusCode::INTERNAL_SERVER_ERROR,
                "Could not read ClimbCompare health".to_string(),
            ));
        }
    };

    let mut runs = contents
        .lines()
        .filter_map(|line| {
            let mut fields = line.splitn(3, '\t');
            let timestamp = fields.next()?;
            let status = fields.next()?;
            let exit_code = fields.next();
            let recorded_at = DateTime::parse_from_rfc3339(timestamp)
                .ok()?
                .with_timezone(&Utc);
            Some(HealthRun {
                succeeded: status == "success",
                recorded_at,
                error: (status != "success").then(|| {
                    format!(
                        "ClimbCompare collect exited with {}",
                        exit_code.unwrap_or("unknown")
                    )
                }),
            })
        })
        .collect::<Vec<_>>();
    runs.sort_by(|a, b| b.recorded_at.cmp(&a.recorded_at));
    Ok(component_health(runs))
}

fn parse_climbcompare_service_runs(contents: &str) -> Vec<ClimbCompareServiceRun> {
    let mut latest = std::collections::HashMap::<String, ClimbCompareServiceRun>::new();
    for line in contents.lines() {
        let mut fields = line.split('\t');
        let (Some(timestamp), Some(service), Some(saved), Some(skipped), Some(errors)) = (
            fields.next(),
            fields.next(),
            fields.next(),
            fields.next(),
            fields.next(),
        ) else {
            tracing::warn!("Ignoring malformed ClimbCompare service health row");
            continue;
        };
        if fields.next().is_some() || service.is_empty() {
            tracing::warn!("Ignoring malformed ClimbCompare service health row");
            continue;
        }

        let recorded_at = match DateTime::parse_from_rfc3339(timestamp) {
            Ok(value) => value.with_timezone(&Utc),
            Err(error) => {
                tracing::warn!("Ignoring ClimbCompare service row with invalid timestamp: {error}");
                continue;
            }
        };
        let counts = (saved.parse::<u64>(), skipped.parse::<u64>(), errors.parse::<u64>());
        let (Ok(saved), Ok(skipped), Ok(errors)) = counts else {
            tracing::warn!("Ignoring ClimbCompare service row with invalid counts");
            continue;
        };

        let run = ClimbCompareServiceRun {
            service: service.to_string(),
            saved,
            skipped,
            errors,
            recorded_at,
        };
        let is_latest = latest
            .get(service)
            .map_or(true, |current| run.recorded_at > current.recorded_at);
        if is_latest {
            latest.insert(service.to_string(), run);
        }
    }

    let mut runs = latest.into_values().collect::<Vec<_>>();
    runs.sort_by(|a, b| a.service.cmp(&b.service));
    runs
}

#[cfg(test)]
mod climbcompare_service_health_tests {
    use super::*;

    #[test]
    fn keeps_the_latest_summary_per_service() {
        let runs = parse_climbcompare_service_runs(
            "2026-12-15T10:00:00Z\tbeta_rocks\t2\t1\t0\n\
             2026-12-16T10:00:00Z\tbeta_rocks\t3\t0\t1\n\
             2026-12-16T10:01:00Z\tclimbit\t1\t2\t0\n",
        );

        assert_eq!(runs.len(), 2);
        assert_eq!(runs[0].service, "beta_rocks");
        assert_eq!((runs[0].saved, runs[0].skipped, runs[0].errors), (3, 0, 1));
        assert_eq!(runs[1].service, "climbit");
        assert_eq!((runs[1].saved, runs[1].skipped, runs[1].errors), (1, 2, 0));
    }
}

fn read_climbcompare_service_health(
    path: &std::path::Path,
) -> Result<Vec<ClimbCompareServiceRun>, (StatusCode, String)> {
    let contents = match std::fs::read_to_string(path) {
        Ok(contents) => contents,
        Err(error) if error.kind() == std::io::ErrorKind::NotFound => return Ok(Vec::new()),
        Err(error) => {
            tracing::error!(
                "Failed to read ClimbCompare service health log {:?}: {:?}",
                path,
                error
            );
            return Err((
                StatusCode::INTERNAL_SERVER_ERROR,
                "Could not read ClimbCompare service health".to_string(),
            ));
        }
    };
    Ok(parse_climbcompare_service_runs(&contents))
}

pub async fn admin_health_handler(
    State(state): State<AppState>,
) -> Result<Json<AdminHealth>, (StatusCode, String)> {
    let rows = sqlx::query_as::<_, SpotHealthRow>(
        r#"
        SELECT spot_id, spot_name, component, succeeded, recorded_at, error
        FROM (
            SELECT
                shr.spot_id,
                s.name AS spot_name,
                shr.component,
                shr.succeeded,
                shr.recorded_at,
                shr.error,
                ROW_NUMBER() OVER (
                    PARTITION BY shr.spot_id, shr.component
                    ORDER BY shr.recorded_at DESC, shr.id DESC
                ) AS run_number
            FROM spot_health_runs shr
            JOIN spots s ON s.id = shr.spot_id
        ) recent_runs
        WHERE run_number <= 5
        ORDER BY spot_name, component, recorded_at DESC
        "#,
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error fetching health history: {:?}", e);
        (
            StatusCode::INTERNAL_SERVER_ERROR,
            "Could not load health history".to_string(),
        )
    })?;

    let mut crags = sqlx::query_as::<_, (Uuid, String)>("SELECT id, name FROM spots ORDER BY name")
        .fetch_all(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error fetching spots for health: {:?}", e);
            (
                StatusCode::INTERNAL_SERVER_ERROR,
                "Could not load crag list".to_string(),
            )
        })?
        .into_iter()
        .map(|(spot_id, spot_name)| SpotHealth {
            spot_id,
            spot_name,
            weather_fetch: component_health(Vec::new()),
            wetness_calculation: component_health(Vec::new()),
        })
        .collect::<Vec<_>>();

    let indices = crags
        .iter()
        .enumerate()
        .map(|(index, crag)| (crag.spot_id, index))
        .collect::<std::collections::HashMap<_, _>>();
    let mut grouped: std::collections::HashMap<(Uuid, String), Vec<HealthRun>> =
        std::collections::HashMap::new();
    for row in rows {
        grouped
            .entry((row.spot_id, row.component))
            .or_default()
            .push(HealthRun {
                succeeded: row.succeeded,
                recorded_at: row.recorded_at,
                error: row.error,
            });
    }
    for ((spot_id, component), runs) in grouped {
        if let Some(index) = indices.get(&spot_id) {
            let health = component_health(runs);
            match component.as_str() {
                "weather_fetch" => crags[*index].weather_fetch = health,
                "wetness_calculation" => crags[*index].wetness_calculation = health,
                _ => {}
            }
        }
    }

    let health_path = std::env::var_os("CLIMBCOMPARE_HEALTH_LOG")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| std::path::PathBuf::from("../compare_data/health/collect-runs.tsv"));
    let climbcompare_fetch = read_climbcompare_health(&health_path)?;
    let service_health_path = std::env::var_os("CLIMBCOMPARE_SERVICE_HEALTH_LOG")
        .map(std::path::PathBuf::from)
        .unwrap_or_else(|| {
            std::path::PathBuf::from("../compare_data/health/collect-services.tsv")
        });
    let climbcompare_services = read_climbcompare_service_health(&service_health_path)?;

    Ok(Json(AdminHealth {
        climbcompare_fetch,
        climbcompare_services,
        crags,
    }))
}

pub async fn delete_report_handler(
    State(state): State<AppState>,
    Path(report_id): Path<Uuid>,
) -> Result<StatusCode, (StatusCode, String)> {
    let result = sqlx::query("DELETE FROM condition_reports WHERE id = $1")
        .bind(report_id)
        .execute(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    if result.rows_affected() == 0 {
        return Err((StatusCode::NOT_FOUND, "Report not found".to_string()));
    }

    Ok(StatusCode::NO_CONTENT)
}

// ==================== Area Suggestions ====================

#[derive(Debug, Serialize, sqlx::FromRow)]
pub struct AreaSuggestion {
    pub id: Uuid,
    pub name: String,
    pub country: String,
    pub created_at: DateTime<Utc>,
}

#[derive(Deserialize)]
pub struct SubmitSuggestionRequest {
    pub name: String,
    pub country: String,
}

/// Public endpoint — submit an area suggestion (no auth required).
/// ON CONFLICT DO NOTHING ensures duplicates are silently ignored.
pub async fn submit_suggestion_handler(
    State(state): State<AppState>,
    Json(req): Json<SubmitSuggestionRequest>,
) -> Result<StatusCode, (StatusCode, String)> {
    let name = req.name.trim().to_string();
    let country = req.country.trim().to_string();

    if name.is_empty() || country.is_empty() {
        return Err((StatusCode::BAD_REQUEST, "Name and country are required".to_string()));
    }

    sqlx::query(
        "INSERT INTO area_suggestions (name, country) VALUES ($1, $2) ON CONFLICT DO NOTHING"
    )
    .bind(&name)
    .bind(&country)
    .execute(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(StatusCode::NO_CONTENT)
}

/// Admin — list all area suggestions, newest first.
pub async fn list_suggestions_handler(
    State(state): State<AppState>,
) -> Result<Json<Vec<AreaSuggestion>>, (StatusCode, String)> {
    let suggestions = sqlx::query_as::<_, AreaSuggestion>(
        "SELECT id, name, country, created_at FROM area_suggestions ORDER BY created_at DESC"
    )
    .fetch_all(&state.db)
    .await
    .map_err(|e| {
        tracing::error!("Database error: {:?}", e);
        (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
    })?;

    Ok(Json(suggestions))
}

/// Admin — delete a single area suggestion by ID.
pub async fn delete_suggestion_handler(
    State(state): State<AppState>,
    Path(suggestion_id): Path<Uuid>,
) -> Result<StatusCode, (StatusCode, String)> {
    let result = sqlx::query("DELETE FROM area_suggestions WHERE id = $1")
        .bind(suggestion_id)
        .execute(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    if result.rows_affected() == 0 {
        return Err((StatusCode::NOT_FOUND, "Suggestion not found".to_string()));
    }

    Ok(StatusCode::NO_CONTENT)
}

/// Admin — delete all area suggestions.
pub async fn delete_all_suggestions_handler(
    State(state): State<AppState>,
) -> Result<StatusCode, (StatusCode, String)> {
    sqlx::query("DELETE FROM area_suggestions")
        .execute(&state.db)
        .await
        .map_err(|e| {
            tracing::error!("Database error: {:?}", e);
            (StatusCode::INTERNAL_SERVER_ERROR, "Database error".to_string())
        })?;

    Ok(StatusCode::NO_CONTENT)
}
