package com.urbaneats.controller;

import java.io.ByteArrayInputStream;
import java.io.File;
import java.io.IOException;
import java.io.InputStream;
import java.io.Serializable;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import java.util.Map;
import java.util.Optional;
import java.util.concurrent.ConcurrentHashMap;

import org.springframework.web.multipart.MultipartFile;

import jakarta.servlet.http.HttpSession;
import jakarta.servlet.http.HttpSessionBindingEvent;
import jakarta.servlet.http.HttpSessionBindingListener;

/**
 * PDFs del formulario de solicitud que se conservan mientras el usuario corrige un error.
 *
 * Un navegador nunca deja que una pagina vuelva a llenar un campo de archivo. Por eso, si el
 * formulario vuelve con errores, los PDF validos que ya se adjuntaron se guardan aqui (en
 * archivos temporales, uno por documento) y al reenviar se usan sin pedirlos otra vez.
 * Se borran al crear la solicitud, al abrir un formulario nuevo o cuando termina la sesion.
 */
public class DocumentosPendientes implements HttpSessionBindingListener, Serializable {

    private static final long serialVersionUID = 1L;
    private static final String ATRIBUTO = "documentosPendientesSolicitud";

    /** Indice del documento (0 = RUT, 1 = Camara...) -> archivo guardado. */
    private final Map<Integer, Guardado> archivos = new ConcurrentHashMap<>();

    private record Guardado(String nombre, String contentType, String ruta, long tamano) implements Serializable {
    }

    /** Los documentos pendientes de esta sesion (los crea si no hay). */
    public static DocumentosPendientes de(HttpSession session) {
        Object actual = session.getAttribute(ATRIBUTO);
        if (actual instanceof DocumentosPendientes pendientes) {
            return pendientes;
        }
        DocumentosPendientes nuevos = new DocumentosPendientes();
        session.setAttribute(ATRIBUTO, nuevos);
        return nuevos;
    }

    /** Borra todo lo guardado (solicitud creada o formulario nuevo). */
    public static void limpiar(HttpSession session) {
        session.removeAttribute(ATRIBUTO); // valueUnbound borra los archivos
    }

    /** Guarda una copia del PDF para el documento i (reemplaza la anterior). */
    public void guardar(int indice, MultipartFile archivo) {
        if (archivo instanceof ArchivoGuardado) {
            return; // ya es el que esta guardado
        }
        try {
            Path temporal = Files.createTempFile("urbaneats-doc-", ".pdf");
            temporal.toFile().deleteOnExit(); // por si la sesion no termina antes de apagar el servidor
            try (InputStream entrada = archivo.getInputStream()) {
                Files.copy(entrada, temporal, StandardCopyOption.REPLACE_EXISTING);
            }
            Guardado anterior = archivos.put(indice, new Guardado(archivo.getOriginalFilename(),
                    archivo.getContentType(), temporal.toString(), archivo.getSize()));
            borrar(anterior);
        } catch (IOException e) {
            quitar(indice); // si no se pudo guardar, se le pedira de nuevo
        }
    }

    public void quitar(int indice) {
        borrar(archivos.remove(indice));
    }

    /** El PDF guardado del documento i, listo para revisarlo y enviarlo como si se acabara de adjuntar. */
    public Optional<MultipartFile> archivo(int indice) {
        Guardado guardado = archivos.get(indice);
        if (guardado == null || !Files.exists(Path.of(guardado.ruta()))) {
            archivos.remove(indice);
            return Optional.empty();
        }
        return Optional.of(new ArchivoGuardado(indice, guardado));
    }

    /** Nombres de los PDF guardados por indice, para mostrarlos en el formulario. */
    public Map<Integer, String> nombres() {
        Map<Integer, String> nombres = new ConcurrentHashMap<>();
        archivos.forEach((indice, guardado) -> nombres.put(indice,
                guardado.nombre() == null ? "documento.pdf" : guardado.nombre()));
        return nombres;
    }

    @Override
    public void valueUnbound(HttpSessionBindingEvent event) {
        archivos.values().forEach(DocumentosPendientes::borrar);
        archivos.clear();
    }

    private static void borrar(Guardado guardado) {
        if (guardado != null) {
            try {
                Files.deleteIfExists(Path.of(guardado.ruta()));
            } catch (IOException ignorado) {
                // es un temporal: si no se pudo borrar, lo limpia el sistema operativo
            }
        }
    }

    /** Un PDF guardado presentado como si viniera del formulario. */
    private static final class ArchivoGuardado implements MultipartFile {

        private final int indice;
        private final Guardado guardado;

        private ArchivoGuardado(int indice, Guardado guardado) {
            this.indice = indice;
            this.guardado = guardado;
        }

        @Override
        public String getName() {
            return "doc_archivo_" + indice;
        }

        @Override
        public String getOriginalFilename() {
            return guardado.nombre();
        }

        @Override
        public String getContentType() {
            return guardado.contentType();
        }

        @Override
        public boolean isEmpty() {
            return guardado.tamano() == 0;
        }

        @Override
        public long getSize() {
            return guardado.tamano();
        }

        @Override
        public byte[] getBytes() throws IOException {
            return Files.readAllBytes(Path.of(guardado.ruta()));
        }

        @Override
        public InputStream getInputStream() throws IOException {
            return new ByteArrayInputStream(getBytes());
        }

        @Override
        public void transferTo(File destino) throws IOException {
            Files.copy(Path.of(guardado.ruta()), destino.toPath(), StandardCopyOption.REPLACE_EXISTING);
        }
    }
}
