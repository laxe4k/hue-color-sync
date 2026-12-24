//! Client du pont Hue : API v2 (HTTPS), avec repli v1 pour le premier pont (BSB001).

use crate::{color::Rgb, config::HueCredentials};
use reqwest::{Client, Method};
use serde::Serialize;
use serde_json::{Value, json};
use std::collections::HashMap;

#[derive(Clone, Debug, Serialize)]
pub struct Light {
    pub id: String,
    pub name: String,
    pub color: bool,
}

#[derive(Clone, Debug, Serialize)]
pub struct Scene {
    pub id: String,
    pub name: String,
    pub room: Option<String>,
    #[serde(skip)]
    group: String,
}

#[derive(Clone)]
pub struct Bridge {
    http: Client,
    base: String,
    username: String,
    pub ip: String,
    pub model: String,
    v2: bool,
}

pub enum Pairing {
    Waiting,
    Done(HueCredentials),
}

/// N'accepte qu'un hôte, avec port facultatif.
pub fn valid_host(host: &str) -> bool {
    !host.is_empty()
        && host.len() <= 255
        && host
            .bytes()
            .all(|b| b.is_ascii_alphanumeric() || matches!(b, b'.' | b'-' | b':'))
}

fn describe(e: reqwest::Error) -> String {
    // L'API v1 place le jeton dans l'adresse : ne jamais l'afficher.
    e.without_url().to_string()
}

pub async fn discover(http: &Client) -> Result<Option<String>, String> {
    let bridges: Value = http
        .get("https://discovery.meethue.com/")
        .send()
        .await
        .and_then(|r| r.error_for_status())
        .map_err(describe)?
        .json()
        .await
        .map_err(describe)?;
    Ok(bridges
        .pointer("/0/internalipaddress")
        .and_then(Value::as_str)
        .filter(|ip| valid_host(ip))
        .map(str::to_owned))
}

/// Une tentative d'appairage ; l'interface la répète tant que le bouton n'est pas pressé.
pub async fn pair(http: &Client, ip: &str) -> Result<Pairing, String> {
    let mut error = String::new();
    for scheme in ["https", "http"] {
        let sent = http
            .post(format!("{scheme}://{ip}/api"))
            .json(&json!({"devicetype": "hue_color_sync#main"}))
            .send()
            .await;
        let body: Value = match sent {
            Ok(res) => match res.json().await {
                Ok(body) => body,
                Err(e) => {
                    error = describe(e);
                    continue;
                }
            },
            Err(e) => {
                error = describe(e);
                continue;
            }
        };
        if let Some(username) = body.pointer("/0/success/username").and_then(Value::as_str) {
            return Ok(Pairing::Done(HueCredentials {
                ip: ip.into(),
                username: username.into(),
            }));
        }
        if body.pointer("/0/error/type").and_then(Value::as_u64) == Some(101) {
            return Ok(Pairing::Waiting);
        }
        error = body
            .pointer("/0/error/description")
            .and_then(Value::as_str)
            .unwrap_or("réponse inattendue du pont")
            .into();
    }
    Err(error)
}

impl Bridge {
    pub async fn connect(http: &Client, creds: &HueCredentials) -> Result<Self, String> {
        let mut error = String::new();
        for scheme in ["https", "http"] {
            let base = format!("{scheme}://{}", creds.ip);
            let sent = http
                .get(format!("{base}/api/{}/config", creds.username))
                .send()
                .await;
            let config: Value = match sent {
                Ok(res) => match res.json().await {
                    Ok(config) => config,
                    Err(e) => {
                        error = describe(e);
                        continue;
                    }
                },
                Err(e) => {
                    error = describe(e);
                    continue;
                }
            };
            // Avec un jeton refusé, le pont renvoie quand même une config publique,
            // sans la liste blanche ni l'adresse du pont.
            if config.get("ipaddress").is_none() {
                return Err("le pont refuse le jeton enregistré, refaites l'appairage".into());
            }
            let model = config
                .get("modelid")
                .and_then(Value::as_str)
                .unwrap_or("inconnu")
                .to_owned();
            return Ok(Self {
                http: http.clone(),
                base,
                username: creds.username.clone(),
                ip: creds.ip.clone(),
                v2: matches!(model.as_str(), "BSB002" | "BSB003"),
                model,
            });
        }
        Err(error)
    }

    async fn call(&self, method: Method, path: &str, body: Option<Value>) -> Result<Value, String> {
        let url = if self.v2 {
            format!("{}/clip/v2/resource/{path}", self.base)
        } else {
            format!("{}/api/{}/{path}", self.base, self.username)
        };
        let mut req = self.http.request(method, url);
        if self.v2 {
            req = req.header("hue-application-key", &self.username);
        }
        if let Some(body) = body {
            req = req.json(&body);
        }
        let res = req.send().await.map_err(describe)?;
        let status = res.status();
        let body: Value = res.json().await.unwrap_or(Value::Null);
        if !status.is_success() {
            let detail = body
                .pointer("/errors/0/description")
                .and_then(Value::as_str)
                .unwrap_or_default();
            return Err(format!("le pont a répondu {status} {detail}"));
        }
        // L'API v1 signale ses erreurs avec un statut 200.
        if let Some(e) = body.pointer("/0/error/description").and_then(Value::as_str) {
            return Err(e.into());
        }
        Ok(body)
    }

    /// Lumières à intensité variable (les prises sont exclues).
    pub async fn lights(&self) -> Result<Vec<Light>, String> {
        let path = if self.v2 { "light" } else { "lights" };
        let body = self.call(Method::GET, path, None).await?;
        let mut lights = if self.v2 {
            lights_v2(&body)
        } else {
            lights_v1(&body)
        };
        lights.sort_by_key(|l| l.name.to_lowercase());
        Ok(lights)
    }

    pub async fn scenes(&self) -> Result<Vec<Scene>, String> {
        let mut scenes = if self.v2 {
            let (scenes, rooms, zones) = tokio::try_join!(
                self.call(Method::GET, "scene", None),
                self.call(Method::GET, "room", None),
                self.call(Method::GET, "zone", None),
            )?;
            scenes_v2(&scenes, &[&rooms, &zones])
        } else {
            let (scenes, groups) = tokio::try_join!(
                self.call(Method::GET, "scenes", None),
                self.call(Method::GET, "groups", None),
            )?;
            scenes_v1(&scenes, &groups)
        };
        scenes.sort_by_key(|s| (s.name.to_lowercase(), s.room.clone()));
        Ok(scenes)
    }

    pub async fn set_color(&self, light: &Light, rgb: Rgb, brightness: f64) -> Result<(), String> {
        let (x, y) = to_xy(rgb);
        let (path, mut body) = if self.v2 {
            (
                format!("light/{}", light.id),
                json!({"on": {"on": true}, "dimming": {"brightness": brightness},
                       "dynamics": {"duration": 1000}}),
            )
        } else {
            let bri = (brightness / 100.0 * 254.0).round().max(1.0) as u8;
            (
                format!("lights/{}/state", light.id),
                json!({"on": true, "bri": bri, "transitiontime": 10}),
            )
        };
        if light.color {
            if self.v2 {
                body["color"] = json!({"xy": {"x": x, "y": y}});
            } else {
                body["xy"] = json!([x, y]);
            }
        }
        self.call(Method::PUT, &path, Some(body)).await.map(drop)
    }

    /// `wanted` est un identifiant de scène ou, à défaut, son nom.
    pub async fn activate_scene(&self, wanted: &str) -> Result<String, String> {
        let scenes = self.scenes().await?;
        let scene =
            find_scene(&scenes, wanted).ok_or_else(|| format!("scène « {wanted} » introuvable"))?;
        let (path, body) = if self.v2 {
            (
                format!("scene/{}", scene.id),
                json!({"recall": {"action": "active"}}),
            )
        } else {
            (
                format!("groups/{}/action", scene.group),
                json!({"scene": scene.id}),
            )
        };
        self.call(Method::PUT, &path, Some(body)).await?;
        Ok(scene.name.clone())
    }
}

fn find_scene<'a>(scenes: &'a [Scene], wanted: &str) -> Option<&'a Scene> {
    let name = wanted.trim().to_lowercase();
    scenes
        .iter()
        .find(|s| s.id == wanted)
        .or_else(|| scenes.iter().find(|s| s.name.trim().to_lowercase() == name))
}

fn string(value: &Value, pointer: &str) -> String {
    value
        .pointer(pointer)
        .and_then(Value::as_str)
        .unwrap_or_default()
        .to_owned()
}

fn items(body: &Value) -> impl Iterator<Item = &Value> {
    body.get("data")
        .and_then(Value::as_array)
        .into_iter()
        .flatten()
}

fn entries(body: &Value) -> impl Iterator<Item = (&String, &Value)> {
    body.as_object().into_iter().flatten()
}

fn lights_v2(body: &Value) -> Vec<Light> {
    items(body)
        .filter(|l| l.get("dimming").is_some_and(Value::is_object))
        .filter(|l| !string(l, "/metadata/archetype").contains("plug"))
        .map(|l| Light {
            id: string(l, "/id"),
            name: string(l, "/metadata/name"),
            color: l.get("color").is_some_and(Value::is_object),
        })
        .collect()
}

fn lights_v1(body: &Value) -> Vec<Light> {
    entries(body)
        .filter(|(_, l)| {
            let kind = string(l, "/type").to_lowercase();
            !kind.contains("plug") && !kind.contains("on/off")
        })
        .map(|(id, l)| Light {
            id: id.clone(),
            name: string(l, "/name"),
            color: l.pointer("/state/xy").is_some(),
        })
        .collect()
}

fn scenes_v2(scenes: &Value, groups: &[&Value]) -> Vec<Scene> {
    let rooms: HashMap<String, String> = groups
        .iter()
        .flat_map(|g| items(g))
        .map(|g| (string(g, "/id"), string(g, "/metadata/name")))
        .collect();
    items(scenes)
        .map(|s| {
            let group = string(s, "/group/rid");
            Scene {
                id: string(s, "/id"),
                name: string(s, "/metadata/name"),
                room: rooms.get(&group).cloned(),
                group,
            }
        })
        .collect()
}

fn scenes_v1(scenes: &Value, groups: &Value) -> Vec<Scene> {
    entries(scenes)
        .map(|(id, s)| {
            let group = s.get("group").and_then(Value::as_str).unwrap_or("0");
            Scene {
                id: id.clone(),
                name: string(s, "/name"),
                room: groups
                    .get(group)
                    .map(|g| string(g, "/name"))
                    .filter(|n| !n.is_empty()),
                group: group.into(),
            }
        })
        .collect()
}

/// sRGB vers CIE xy (matrice « Wide RGB D65 » de Philips).
fn to_xy(Rgb(r, g, b): Rgb) -> (f64, f64) {
    let linear = |c: u8| {
        let c = f64::from(c) / 255.0;
        if c > 0.04045 {
            ((c + 0.055) / 1.055).powf(2.4)
        } else {
            c / 12.92
        }
    };
    let (r, g, b) = (linear(r), linear(g), linear(b));
    let x = r * 0.6645 + g * 0.1543 + b * 0.1620;
    let y = r * 0.2839 + g * 0.6684 + b * 0.0477;
    let z = r * 0.0001 + g * 0.0723 + b * 0.9860;
    let total = x + y + z;
    if total <= 0.0 {
        return (0.3127, 0.3290);
    }
    let round = |v: f64| (v * 10_000.0).round() / 10_000.0;
    (round(x / total), round(y / total))
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn converts_to_xy() {
        assert_eq!(to_xy(Rgb(0, 0, 0)), (0.3127, 0.3290));
        let (x, y) = to_xy(Rgb(255, 0, 0));
        assert!((x - 0.7006).abs() < 0.001 && (y - 0.2993).abs() < 0.001);
    }

    #[test]
    fn v2_lights_exclude_plugs_and_flag_white_bulbs() {
        let body = json!({"data": [
            {"id": "a", "metadata": {"name": "Salon", "archetype": "sultan_bulb"}, "dimming": {}, "color": {}},
            {"id": "b", "metadata": {"name": "Blanche", "archetype": "sultan_bulb"}, "dimming": {}},
            {"id": "c", "metadata": {"name": "Prise", "archetype": "plug"}}
        ]});
        let lights = lights_v2(&body);
        assert_eq!(lights.len(), 2);
        assert!(lights[0].color && !lights[1].color);
    }

    #[test]
    fn finds_scene_by_id_then_name() {
        let scenes = scenes_v2(
            &json!({"data": [
                {"id": "1", "metadata": {"name": "Streaming"}, "group": {"rid": "r"}},
                {"id": "2", "metadata": {"name": "Streaming"}, "group": {"rid": "z"}}
            ]}),
            &[&json!({"data": [{"id": "r", "metadata": {"name": "Salon"}}]})],
        );
        assert_eq!(scenes[0].room.as_deref(), Some("Salon"));
        assert_eq!(find_scene(&scenes, "2").unwrap().id, "2");
        assert_eq!(find_scene(&scenes, "streaming").unwrap().id, "1");
        assert!(find_scene(&scenes, "nuit").is_none());
    }

    #[test]
    fn validates_hosts() {
        assert!(valid_host("192.168.1.6") && valid_host("127.0.0.1:9000"));
        assert!(!valid_host("") && !valid_host("a/b") && !valid_host("u@h"));
    }
}
