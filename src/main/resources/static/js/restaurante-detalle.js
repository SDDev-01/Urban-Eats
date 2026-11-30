/* El restaurante y sus platos los renderiza Thymeleaf desde RestauranteDetalleController.
   Este archivo solo maneja: filtros por categoría, modal de detalle y carrito. */

const PALETA_COLORES = ['#d5f5e3', '#fef9e7', '#e8f4fd', '#fdecea', '#f0e6ff', '#fff3e0'];

let productoSeleccionado = null;
let cantidadModal = 1;

function colorPorId(id) {
  return PALETA_COLORES[id % PALETA_COLORES.length];
}

/* ---- HERO: el degradado depende del id, por eso se aplica en cliente ---- */

function pintarHero() {
  const hero = document.getElementById('restaurante-hero');
  if (!hero) return;
  const id = parseInt(hero.dataset.id);
  if (isNaN(id)) return;
  hero.style.background = 'linear-gradient(135deg, #a42828 0%, #f7643b 100%)';
}

/* ---- FILTROS: muestran u ocultan las tarjetas que ya están en el DOM ---- */

function iniciarFiltros() {
  const wrap = document.querySelector('.filtros-wrap');
  if (!wrap) return;

  wrap.querySelectorAll('.btn-filtro').forEach(btn => {
    btn.addEventListener('click', () => {
      wrap.querySelectorAll('.btn-filtro').forEach(b => b.classList.remove('activo'));
      btn.classList.add('activo');
      aplicarFiltro(btn.dataset.categoria);
    });
  });
}

function aplicarFiltro(categoria) {
  const tarjetas = document.querySelectorAll('.producto-card');
  let visibles = 0;

  tarjetas.forEach(card => {
    const coincide = categoria === 'todos' || card.dataset.categoria === categoria;
    card.style.display = coincide ? '' : 'none';
    if (coincide) visibles++;
  });

  mostrarVacio(visibles === 0);
}

function mostrarVacio(vacio) {
  const grid = document.getElementById('productos-grid');
  let aviso = document.getElementById('aviso-vacio');

  if (!vacio) {
    if (aviso) aviso.remove();
    return;
  }
  if (aviso) return;

  aviso = document.createElement('p');
  aviso.id = 'aviso-vacio';
  aviso.style.cssText = 'text-align:center;color:var(--texto-gris);padding:3rem;grid-column:1/-1;';
  aviso.textContent = 'No hay productos disponibles en esta categoría.';
  grid.appendChild(aviso);
}

/* ---- COLOR DE FONDO DE CADA TARJETA ---- */

function pintarFondos() {
  document.querySelectorAll('.btn-ver').forEach(btn => {
    const wrap = btn.closest('.producto-card').querySelector('.producto-img-wrap');
    if (wrap) wrap.style.background = colorPorId(parseInt(btn.dataset.id));
  });
}

/* ---- MODAL: los datos salen de los data-* que puso Thymeleaf ---- */

function iniciarBotonesVer() {
  document.querySelectorAll('.btn-ver').forEach(btn => {
    btn.addEventListener('click', () => abrirModal(btn.dataset));
  });
}

function abrirModal(datos) {
  // productoDesdeDataset (app.js) lee los data-* que puso Thymeleaf: id, precio, cocina,
  // disponibilidad, calorias, etiquetas y alergenos.
  productoSeleccionado = window.UE.productoDesdeDataset(datos);
  cantidadModal = 1;

  const color = colorPorId(productoSeleccionado.id);

  document.getElementById('modal-titulo').textContent = productoSeleccionado.nombre;
  document.getElementById('modal-categoria').textContent = productoSeleccionado.categoria || '';
  document.getElementById('modal-nombre').textContent = productoSeleccionado.nombre;
  document.getElementById('modal-descripcion').textContent = productoSeleccionado.descripcion;
  document.getElementById('detalle-cantidad').textContent = cantidadModal;

  // Foto del plato si existe (images/platos); si no, el icono de siempre.
  document.getElementById('modal-imagen-wrap').innerHTML = productoSeleccionado.imagen
    ? `<img class="detalle-img" src="${window.UE.escaparHTML(productoSeleccionado.imagen)}" alt="${window.UE.escaparHTML(productoSeleccionado.nombre)}">`
    : `<div class="detalle-img-fallback" style="background:${color}; font-size:5rem; display:flex; align-items:center; justify-content:center;">🍽️</div>`;

  // Informacion nutricional y sello Balanceado (orientativa, no es consejo medico).
  document.getElementById('modal-stats').innerHTML = window.UE.infoNutricionalHTML(productoSeleccionado);
  document.getElementById('btn-agregar-carrito').disabled = !productoSeleccionado.disponible;

  actualizarPrecioModal();
  document.getElementById('modal-detalle').classList.add('abierto');
}

function actualizarPrecioModal() {
  if (!productoSeleccionado) return;
  const total = productoSeleccionado.precio * cantidadModal;
  document.getElementById('modal-precio').textContent = `$${total.toLocaleString('es-CO')} COP`;
}

/* ---- LISTENERS DEL MODAL Y CARRITO ---- */

document.getElementById('modal-cerrar-btn').addEventListener('click', () => {
  document.getElementById('modal-detalle').classList.remove('abierto');
});

document.getElementById('modal-detalle').addEventListener('click', (e) => {
  if (e.target === document.getElementById('modal-detalle')) {
    document.getElementById('modal-detalle').classList.remove('abierto');
  }
});

document.getElementById('btn-mas').addEventListener('click', () => {
  cantidadModal++;
  document.getElementById('detalle-cantidad').textContent = cantidadModal;
  actualizarPrecioModal();
});

document.getElementById('btn-menos').addEventListener('click', () => {
  if (cantidadModal > 1) {
    cantidadModal--;
    document.getElementById('detalle-cantidad').textContent = cantidadModal;
    actualizarPrecioModal();
  }
});

document.getElementById('btn-agregar-carrito').addEventListener('click', () => {
  if (!productoSeleccionado) return;
  // agregarPlatoAlCarrito (app.js) valida disponibilidad y que el carrito sea de una sola cocina.
  if (window.UE.agregarPlatoAlCarrito(productoSeleccionado, cantidadModal)) {
    document.getElementById('modal-detalle').classList.remove('abierto');
  }
});

/* ---- ARRANQUE ---- */

function inicializarDetalle() {
  pintarHero();
  pintarFondos();
  iniciarFiltros();
  iniciarBotonesVer();
}

if (document.readyState === 'loading') {
  document.addEventListener('DOMContentLoaded', inicializarDetalle);
} else {
  inicializarDetalle();
}
