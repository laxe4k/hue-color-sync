//! Couleur d'une pochette. Portage fidèle de l'algorithme d'overlays-twitch
//! (`src/composables/useDotField.ts`), pour que lampes et overlays s'accordent.

use image::{ImageReader, Limits, Rgba, RgbaImage};
use serde::{Deserialize, Serialize};
use std::{collections::HashMap, io::Cursor};

const SIZE: u32 = 100;
const MIN_HSL_LIGHTNESS: f64 = 0.55;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rgb(pub u8, pub u8, pub u8);

impl Serialize for Rgb {
    fn serialize<S: serde::Serializer>(&self, s: S) -> Result<S::Ok, S::Error> {
        s.collect_str(&format_args!("#{:02x}{:02x}{:02x}", self.0, self.1, self.2))
    }
}

impl<'de> Deserialize<'de> for Rgb {
    fn deserialize<D: serde::Deserializer<'de>>(d: D) -> Result<Self, D::Error> {
        Self::from_hex(&String::deserialize(d)?)
            .ok_or_else(|| serde::de::Error::custom("couleur attendue au format #rrggbb"))
    }
}

impl Rgb {
    pub fn from_hex(raw: &str) -> Option<Self> {
        let hex = raw.trim().trim_start_matches('#');
        if hex.len() != 6 || !hex.bytes().all(|b| b.is_ascii_hexdigit()) {
            return None;
        }
        let n = u32::from_str_radix(hex, 16).ok()?;
        Some(Self((n >> 16) as u8, (n >> 8) as u8, n as u8))
    }
}

/// Décode une pochette (JPEG, PNG ou WebP) et en calcule la couleur.
pub fn from_artwork(bytes: &[u8]) -> Result<Rgb, String> {
    let mut reader = ImageReader::new(Cursor::new(bytes))
        .with_guessed_format()
        .map_err(|e| e.to_string())?;
    let mut limits = Limits::default();
    limits.max_image_width = Some(4096);
    limits.max_image_height = Some(4096);
    limits.max_alloc = Some(128 * 1024 * 1024);
    reader.limits(limits);
    let image = reader.decode().map_err(|e| e.to_string())?;
    Ok(from_pixels(&shrink(image.to_rgba8())))
}

/// Réduit à 100×100 comme `drawImage` dans Chromium : moitiés successives, puis
/// interpolation bilinéaire. Un autre filtre change nettement certaines couleurs.
fn shrink(mut image: RgbaImage) -> RgbaImage {
    while image.width().min(image.height()) >= 2 * SIZE {
        image = RgbaImage::from_fn(image.width() / 2, image.height() / 2, |x, y| {
            let at = |dx, dy| image.get_pixel(2 * x + dx, 2 * y + dy).0.map(u16::from);
            let (a, b, c, d) = (at(0, 0), at(1, 0), at(0, 1), at(1, 1));
            Rgba(std::array::from_fn(|i| {
                ((a[i] + b[i] + c[i] + d[i]) / 4) as u8
            }))
        });
    }
    // Les deux pixels voisins et le poids du second, sur un axe.
    let axis = |i: u32, len: u32| {
        let pos = ((f64::from(i) + 0.5) * f64::from(len) / f64::from(SIZE) - 0.5).max(0.0);
        let first = (pos as u32).min(len - 1);
        (first, (first + 1).min(len - 1), pos.fract())
    };
    RgbaImage::from_fn(SIZE, SIZE, |x, y| {
        let (x0, x1, fx) = axis(x, image.width());
        let (y0, y1, fy) = axis(y, image.height());
        let at = |x, y| image.get_pixel(x, y).0.map(f64::from);
        let (a, b, c, d) = (at(x0, y0), at(x1, y0), at(x0, y1), at(x1, y1));
        Rgba(std::array::from_fn(|i| {
            let top = a[i] * (1.0 - fx) + b[i] * fx;
            let bottom = c[i] * (1.0 - fx) + d[i] * fx;
            (top * (1.0 - fy) + bottom * fy).round() as u8
        }))
    })
}

/// `rgba` : au moins un pixel, quatre octets chacun.
pub fn from_pixels(rgba: &[u8]) -> Rgb {
    let [r, g, b] = lighten_if_too_dark(dominant(rgba));
    let byte = |c: f64| (c * 255.0).round() as u8;
    Rgb(byte(r), byte(g), byte(b))
}

fn max_min([r, g, b]: [f64; 3]) -> (f64, f64) {
    (r.max(g).max(b), r.min(g).min(b))
}

fn saturation(rgb: [f64; 3]) -> f64 {
    let (max, min) = max_min(rgb);
    if max == 0.0 { 0.0 } else { (max - min) / max }
}

fn sum(rgb: [f64; 3]) -> f64 {
    rgb.iter().sum()
}

#[derive(Default)]
struct Bucket {
    count: f64,
    rgb: [f64; 3],
    saturation: f64,
}

/// Couleur dominante, canaux de 0 à 1.
fn dominant(rgba: &[u8]) -> [f64; 3] {
    let (all, _) = rgba.as_chunks::<4>();
    let to_rgb = |p: &[u8; 4]| [p[0], p[1], p[2]].map(f64::from);

    // `buckets` garde l'ordre d'apparition : à score égal, le premier l'emporte.
    let mut buckets: Vec<Bucket> = Vec::new();
    let mut index: HashMap<[u8; 3], usize> = HashMap::new();
    let mut pixels = Vec::new();
    for p in all {
        let rgb = to_rgb(p);
        if p[3] < 128 || sum(rgb) / 3.0 <= 30.0 {
            continue;
        }
        pixels.push(rgb);
        let saturation = saturation(rgb);
        if saturation < 0.2 {
            continue;
        }
        let i = *index
            .entry([p[0] / 20, p[1] / 20, p[2] / 20])
            .or_insert_with(|| {
                buckets.push(Bucket::default());
                buckets.len() - 1
            });
        let bucket = &mut buckets[i];
        bucket.count += 1.0;
        for (total, channel) in bucket.rgb.iter_mut().zip(rgb) {
            *total += channel;
        }
        bucket.saturation += saturation;
    }
    if pixels.is_empty() {
        pixels = all.iter().map(to_rgb).collect();
    }

    let mut best = None;
    let mut best_score = 0.0;
    for bucket in &buckets {
        let score =
            bucket.count / pixels.len() as f64 * 0.7 + bucket.saturation / bucket.count * 0.3;
        if score > best_score {
            best = Some(bucket);
            best_score = score;
        }
    }
    let mut rgb = match best {
        Some(bucket) => bucket.rgb.map(|total| total / bucket.count),
        // Image en niveaux de gris : premier pixel le plus lumineux.
        None => pixels
            .into_iter()
            .reduce(|a, b| if sum(b) > sum(a) { b } else { a })
            .unwrap_or_default(),
    };

    let boost = match saturation(rgb) {
        s if s > 0.7 => 1.1,
        s if s > 0.4 => 1.2,
        _ => 1.4,
    };
    let center = sum(rgb) / 3.0;
    rgb = rgb.map(|c| (center + (c - center) * boost).clamp(0.0, 255.0));
    let brightness = sum(rgb) / 3.0;
    if brightness < 120.0 {
        let lift = (120.0 - brightness) * 0.8;
        rgb = rgb.map(|c| (c + lift).min(255.0));
    }
    rgb.map(|c| c / 255.0)
}

/// Remonte la luminosité HSL à 55 % en conservant teinte et saturation.
fn lighten_if_too_dark(rgb: [f64; 3]) -> [f64; 3] {
    let [r, g, b] = rgb;
    let (max, min) = max_min(rgb);
    let lightness = (max + min) / 2.0;
    if lightness >= MIN_HSL_LIGHTNESS {
        return rgb;
    }
    let delta = max - min;
    let mut saturation = 0.0;
    let mut section = 0.0; // teinte, de 0 à 6
    if delta != 0.0 {
        saturation = delta / (1.0 - (2.0 * lightness - 1.0).abs());
        section = if max == r {
            (g - b) / delta
        } else if max == g {
            (b - r) / delta + 2.0
        } else {
            (r - g) / delta + 4.0
        };
        if section < 0.0 {
            section += 6.0;
        }
    }
    let chroma = (1.0 - (2.0 * MIN_HSL_LIGHTNESS - 1.0).abs()) * saturation;
    let secondary = chroma * (1.0 - (section % 2.0 - 1.0).abs());
    let offset = MIN_HSL_LIGHTNESS - chroma / 2.0;
    let adjusted = match section {
        s if s < 1.0 => [chroma, secondary, 0.0],
        s if s < 2.0 => [secondary, chroma, 0.0],
        s if s < 3.0 => [0.0, chroma, secondary],
        s if s < 4.0 => [0.0, secondary, chroma],
        s if s < 5.0 => [secondary, 0.0, chroma],
        _ => [chroma, 0.0, secondary],
    };
    adjusted.map(|c| c + offset)
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Résultats produits par le code TypeScript d'overlays-twitch
    /// sur les mêmes pixels pseudo-aléatoires.
    #[test]
    fn matches_overlays_twitch() {
        let expected = [
            ((1, 0, 256, false), Rgb(38, 242, 141)),
            ((2, 0, 90, false), Rgb(101, 99, 182)),
            ((3, 120, 60, false), Rgb(182, 123, 123)),
            ((4, 0, 30, false), Rgb(140, 140, 140)),
            ((5, 40, 200, true), Rgb(239, 239, 239)),
            ((6, 60, 40, false), Rgb(125, 124, 156)),
            ((7, 0, 1, false), Rgb(140, 140, 140)),
            ((8, 20, 130, false), Rgb(213, 67, 170)),
        ];
        for ((seed, lo, span, grey), rgb) in expected {
            let mut x: u32 = seed;
            let mut next = || {
                x = x.wrapping_mul(1_103_515_245).wrapping_add(12345);
                x >> 16
            };
            let mut data = Vec::new();
            for _ in 0..10_000 {
                let mut c = [0; 3].map(|_| (lo + next() % span) as u8);
                if grey {
                    c = [c[0]; 3];
                }
                data.extend(c);
                data.push(if next() % 4 == 0 { 100 } else { 255 });
            }
            assert_eq!(from_pixels(&data), rgb, "graine {seed}");
        }
    }

    #[test]
    fn shrinks_any_size() {
        for (w, h) in [(1, 1), (100, 100), (199, 640), (601, 600)] {
            let small = shrink(RgbaImage::from_pixel(w, h, Rgba([200, 40, 40, 255])));
            assert_eq!(small.dimensions(), (SIZE, SIZE));
            assert!(small.pixels().all(|p| p.0 == [200, 40, 40, 255]));
        }
    }

    #[test]
    fn rejects_non_images() {
        assert!(from_artwork(b"<html>").is_err());
    }

    #[test]
    fn rejects_bad_hex() {
        for raw in ["", "#fff", "#gggggg", "#é1234"] {
            assert_eq!(Rgb::from_hex(raw), None);
        }
        assert_eq!(Rgb::from_hex("#b41428"), Some(Rgb(180, 20, 40)));
    }
}
