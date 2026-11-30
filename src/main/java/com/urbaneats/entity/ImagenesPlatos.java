package com.urbaneats.entity;

import java.text.Normalizer;
import java.util.Map;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.core.io.ClassPathResource;

/**
 * Busca la foto de un plato por su nombre en static/images/platos/.
 * Ejemplo: "Ajiaco santafereño" -> /images/platos/ajiaco-santafereno.jpg
 * Los platos que crea una cocina y no tienen foto siguen mostrando el icono.
 */
public final class ImagenesPlatos {

    private static final String CARPETA = "static/images/platos/";
    private static final String SIN_IMAGEN = "";
    private static final Map<String, String> CACHE = new ConcurrentHashMap<>();

    private ImagenesPlatos() {
    }

    /** Ruta web de la foto, o null si no hay archivo para ese nombre. */
    public static String ruta(String nombre) {
        if (nombre == null || nombre.isBlank()) {
            return null;
        }
        String ruta = CACHE.computeIfAbsent(nombre, n -> {
            String archivo = slug(n) + ".jpg";
            return new ClassPathResource(CARPETA + archivo).exists() ? "/images/platos/" + archivo : SIN_IMAGEN;
        });
        return ruta.isEmpty() ? null : ruta;
    }

    /** Minusculas, sin tildes y con guiones: "Pollo asado 1/4" -> "pollo-asado-1-4". */
    static String slug(String texto) {
        String sinTildes = Normalizer.normalize(texto, Normalizer.Form.NFD).replaceAll("\\p{M}", "");
        return sinTildes.toLowerCase().replaceAll("[^a-z0-9]+", "-").replaceAll("(^-|-$)", "");
    }
}
