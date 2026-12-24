/**
 * Road shapes in the map editor.
 * A road can have several parts (MultiLineString); every part must survive an edit.
 * The server always sends WGS84, so other coordinates are treated as unusable.
 */
(function () {
    'use strict';

    function toPoint(raw) {
        const lng = raw && Number(raw[0]);
        const lat = raw && Number(raw[1]);
        const valid =
            Number.isFinite(lng) && Number.isFinite(lat) && Math.abs(lng) <= 180 && Math.abs(lat) <= 90;
        return valid ? [lng, lat] : null;
    }

    /** Every part of a LineString or MultiLineString as [lng, lat] points; [] when unusable. */
    function lineParts(input) {
        const geometry = input && input.type === 'Feature' ? input.geometry : input;
        if (!geometry || !Array.isArray(geometry.coordinates)) {
            return [];
        }
        let raw = null;
        if (geometry.type === 'LineString') {
            raw = [geometry.coordinates];
        } else if (geometry.type === 'MultiLineString') {
            raw = geometry.coordinates;
        } else {
            return [];
        }
        const parts = raw.map(function (part) {
            return Array.isArray(part) ? part.map(toPoint) : [];
        });
        const usable = parts.every(function (part) {
            return part.length >= 2 && part.every(Boolean);
        });
        return usable ? parts : [];
    }

    /** GeoJSON for the parts: a LineString for one part, a MultiLineString for more. */
    function fromParts(parts) {
        if (!parts || !parts.length) {
            return null;
        }
        const copy = parts.map(function (part) {
            return part.map(function (point) {
                return [point[0], point[1]];
            });
        });
        return copy.length === 1
            ? { type: 'LineString', coordinates: copy[0] }
            : { type: 'MultiLineString', coordinates: copy };
    }

    /** [west, south, east, north] around all parts. */
    function bounds(parts) {
        const points = parts.flat();
        const lngs = points.map((point) => point[0]);
        const lats = points.map((point) => point[1]);
        return [Math.min(...lngs), Math.min(...lats), Math.max(...lngs), Math.max(...lats)];
    }

    window.GeometryNormalize = { lineParts, fromParts, bounds };
})();
