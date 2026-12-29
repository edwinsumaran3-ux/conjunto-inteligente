"""Secciones de columna: rectangular, T, L y circular.

Coordenadas en cm con origen en el centro del rectángulo envolvente
(giro 0). Las propiedades se calculan respecto del centroide bruto.

Distribución del acero por grupos. Cada grupo es
(cantidad, diámetro) y las barras se colocan a rc + Øestribo + db/2 de la cara.
"""
from __future__ import annotations

import math
from dataclasses import dataclass, field

import numpy as np

from .config import GIROS, TipoSeccion, acero
from .geometria import Rect, area_centroide, inercias, reparto, rotar

Grupo = tuple[int, str]     # (cantidad, diámetro)


@dataclass
class Barra:
    x: float
    y: float
    diametro: str
    grupo: str
    numero: int = 0

    @property
    def area(self) -> float:
        return acero(self.diametro).area

    @property
    def db(self) -> float:
        return acero(self.diametro).db


@dataclass
class RectCorte:
    """Rectángulo resistente al corte en una dirección. d: de la fibra extrema a la barra más alejada (E.060 cap. 2);
    0.8·largo solo en secciones circulares (11.3.3) o si el rectángulo no tiene barras."""
    rol: str                        # "Sección", "Principal", "Secundario"
    piezas: list[Rect]
    direccion: str                  # "X" o "Y"
    d_real: float | None = None

    @property
    def largo(self) -> float:       # dimensión paralela al cortante
        return max(p.ancho if self.direccion == "X" else p.alto for p in self.piezas)

    @property
    def bw(self) -> float:          # dimensión perpendicular al cortante
        return sum(p.alto if self.direccion == "X" else p.ancho for p in self.piezas)

    @property
    def d(self) -> float:
        return self.d_real if self.d_real is not None else 0.8 * self.largo

    @property
    def area(self) -> float:
        return sum(p.area for p in self.piezas)


class Seccion:
    """Base común. Las subclases definen _contorno, _nucleo, _barras y _rects."""
    tipo: TipoSeccion

    def __init__(self, rc: float, estribo: str, giro: int = 0):
        if giro not in GIROS:
            raise ValueError(f"giro debe ser uno de {GIROS}")
        self.rc = rc
        self.estribo = estribo
        self.giro = giro
        self.contorno: np.ndarray | None = None
        self.nucleo: np.ndarray | None = None
        self.barras: list[Barra] = []
        self._decomp: list[list[tuple[str, list[Rect]]]] = []
        self._construir()
        self._numerar()
        self._aplicar_giro()

    # --- a implementar -------------------------------------------------------
    def _construir(self) -> None:
        raise NotImplementedError

    @property
    def designacion(self) -> str:
        raise NotImplementedError

    # --- utilidades ----------------------------------------------------------
    @property
    def de(self) -> float:
        return acero(self.estribo).db

    def inset(self, diametro: str) -> float:
        return self.rc + self.de + acero(diametro).db / 2.0

    def _aplicar_giro(self) -> None:
        """Giro horario."""
        if not self.giro:
            return
        g = -self.giro
        self.contorno = rotar(self.contorno, g)
        self.nucleo = rotar(self.nucleo, g)
        for b in self.barras:
            b.x, b.y = rotar(np.array([[b.x, b.y]]), g)[0]
        self._decomp = [[(rol, [p.rotado(g) for p in piezas]) for rol, piezas in dec]
                        for dec in self._decomp]

    def _origen_numeracion(self) -> tuple[float, float]:
        return 0.0, 0.0

    def _numerar(self) -> None:
        """Numeración de las barras: ángulo horario desde +y alrededor del origen local,
        calculado sin giro (la numeración no cambia al girar la sección)."""
        ox, oy = self._origen_numeracion()

        def angulo(b: Barra) -> float:
            return round(math.atan2(b.x - ox, b.y - oy) % (2 * math.pi), 9)

        orden = sorted(self.barras, key=angulo)
        for k, b in enumerate(orden, start=1):
            b.numero = k
        self.barras = orden

    def barra(self, numero: int) -> Barra:
        for b in self.barras:
            if b.numero == numero:
                return b
        raise KeyError(f"No existe la barra {numero}")

    def barra_cercana(self, x: float, y: float) -> Barra:
        return min(self.barras, key=lambda b: (b.x - x) ** 2 + (b.y - y) ** 2)

    def _local_a_global(self, x: float, y: float) -> tuple[float, float]:
        q = rotar(np.array([[x, y]]), -self.giro)[0]
        return float(q[0]), float(q[1])

    # --- propiedades ---------------------------------------------------------
    @property
    def es_circular(self) -> bool:
        return False

    def _geo(self, clave: str, poligono: np.ndarray, calcular):
        """Propiedad geométrica memorizada mientras el polígono sea el mismo objeto (contorno y núcleo se
        reemplazan, nunca se modifican en su lugar); el diseño las pide miles de veces."""
        cache = self.__dict__.setdefault("_cache_geo", {})
        previo = cache.get(clave)
        if previo is None or previo[0] is not poligono:
            previo = cache[clave] = (poligono, calcular(poligono))
        return previo[1]

    @property
    def ag(self) -> float:
        return self._geo("ac_contorno", self.contorno, area_centroide)[0]

    @property
    def centroide(self) -> tuple[float, float]:
        ref = self.__dict__.get("_centroide_ref")    # núcleo como sección (21.6.4.1 d): el centro de la sección completa
        if ref is not None:
            return ref
        _, cx, cy = self._geo("ac_contorno", self.contorno, area_centroide)
        return cx, cy

    @property
    def ach(self) -> float:
        return self._geo("ac_nucleo", self.nucleo, area_centroide)[0]

    @property
    def ast(self) -> float:
        return sum(b.area for b in self.barras)

    @property
    def cuantia(self) -> float:
        return self.ast / self.ag

    @property
    def ix(self) -> float:
        return self._geo("inercias", self.contorno, inercias)[0]

    @property
    def iy(self) -> float:
        return self._geo("inercias", self.contorno, inercias)[1]

    @property
    def caja(self) -> Rect:
        c = self.contorno
        return Rect(c[:, 0].min(), c[:, 1].min(), c[:, 0].max(), c[:, 1].max())

    @property
    def caja_nucleo(self) -> Rect:
        c = self.nucleo
        return Rect(c[:, 0].min(), c[:, 1].min(), c[:, 0].max(), c[:, 1].max())

    def _barras_esquina(self) -> list[Barra]:
        return [b for b in self.barras if b.grupo == "Esquinas"] or self.barras

    @property
    def dx(self) -> float:
        """Peralte efectivo para Mx: profundidad en Y hasta la barra de esquina más alejada."""
        ys = [b.y for b in self._barras_esquina()]
        c = self.caja
        return max(c.y1 - min(ys), max(ys) - c.y0)

    @property
    def dy(self) -> float:
        """Peralte efectivo para My (profundidad en X)."""
        xs = [b.x for b in self._barras_esquina()]
        c = self.caja
        return max(c.x1 - min(xs), max(xs) - c.x0)

    @property
    def dim_min(self) -> float:
        """Menor dimensión del elemento; T y L la redefinen con sus anchos y peralte."""
        return min(min(p.ancho, p.alto) for dec in self._decomp for _, ps in dec for p in ps)

    @property
    def dim_max(self) -> float:
        c = self.caja
        return max(c.ancho, c.alto)

    @property
    def db_min(self) -> float:
        return min(b.db for b in self.barras)

    def rects_corte(self, direccion: str) -> list[RectCorte]:
        """Rectángulo principal (y secundario) resistentes al corte en X o Y."""
        def largo(r: Rect) -> float:
            return r.ancho if direccion == "X" else r.alto
        dec = max(self._decomp, key=lambda d: max(largo(p) for p in d[0][1]))
        return [RectCorte(rol, piezas, direccion, self._d_corte(piezas, direccion)) for rol, piezas in dec]

    def _d_corte(self, piezas: list[Rect], direccion: str) -> float | None:
        """d (cm) del rectángulo en la dirección del corte: de la cara a la barra más alejada, en el sentido que da el
        menor (el corte cambia de signo). None si en la pieza más larga no hay barras."""
        p = max(piezas, key=lambda r: r.ancho if direccion == "X" else r.alto)
        cs = [b.x if direccion == "X" else b.y for b in self.barras if p.contiene(b.x, b.y)]
        if not cs:
            return None
        lo, hi = (p.x0, p.x1) if direccion == "X" else (p.y0, p.y1)
        return min(hi - min(cs), max(cs) - lo)

    @property
    def d_corto(self) -> float:
        """d (cm) en la dirección más corta, para el tope d/2 de 11.5.5.1: la menor dimensión menos el recubrimiento al
        eje de la barra más gruesa."""
        return self.dim_min - self.inset(max((b.diametro for b in self.barras), key=lambda d: acero(d).db))

    def brazos(self) -> list[Rect]:
        """Brazos completos de la sección para el confinamiento: el rectángulo principal de cada descomposición.

        En T y L se traslapan en el encuentro (cada brazo llega hasta la cara exterior del otro); una sección
        rectangular tiene un solo brazo.
        """
        out: list[Rect] = []
        for dec in self._decomp:
            ps = dec[0][1]
            r = Rect(min(p.x0 for p in ps), min(p.y0 for p in ps), max(p.x1 for p in ps), max(p.y1 for p in ps))
            if not any(abs(r.x0 - o.x0) + abs(r.y0 - o.y0) + abs(r.x1 - o.x1) + abs(r.y1 - o.y1) < 1e-6 for o in out):
                out.append(r)
        return out

    @property
    def texto_acero(self) -> str:
        cuenta: dict[str, int] = {}
        for b in self.barras:
            cuenta[b.diametro] = cuenta.get(b.diametro, 0) + 1
        orden = sorted(cuenta, key=lambda d: -acero(d).db)
        return " + ".join(f"{cuenta[d]}{d}" for d in orden)

    def resumen(self) -> dict:
        return {
            "Ag": self.ag, "Ach": self.ach, "As": self.ast, "rho_%": 100 * self.cuantia,
            "dx": self.dx, "dy": self.dy, "Ix": self.ix, "Iy": self.iy,
        }


# ---------------------------------------------------------------------------
class SeccionRectangular(Seccion):
    tipo = TipoSeccion.RECTANGULAR

    def __init__(self, b: float, h: float, rc: float,
                 esquinas: str, laterales_x: Grupo = (0, 'Ø5/8"'),
                 laterales_y: Grupo = (0, 'Ø5/8"'), estribo: str = 'Ø3/8"'):
        """b: dimensión X, h: dimensión Y. Laterales (c/cara) excluyen esquinas."""
        self.b, self.h = b, h
        self.g_esq, self.g_lx, self.g_ly = esquinas, laterales_x, laterales_y
        super().__init__(rc, estribo, 0)

    def _construir(self) -> None:
        b, h, rc = self.b, self.h, self.rc
        self.contorno = Rect(-b / 2, -h / 2, b / 2, h / 2).poligono()
        self.nucleo = Rect(-b / 2 + rc, -h / 2 + rc, b / 2 - rc, h / 2 - rc).poligono()
        ie = self.inset(self.g_esq)
        xe, ye = b / 2 - ie, h / 2 - ie
        for sx, sy in ((-1, -1), (1, -1), (1, 1), (-1, 1)):
            self.barras.append(Barra(sx * xe, sy * ye, self.g_esq, "Esquinas"))
        # las laterales apoyadas en el estribo (a rc + de + db/2 de su propio diámetro), repartidas entre las esquinas
        n, d = self.g_lx
        yl = h / 2 - self.inset(d)
        for x in reparto(-xe, xe, n):
            self.barras += [Barra(x, yl, d, "Laterales X"), Barra(x, -yl, d, "Laterales X")]
        n, d = self.g_ly
        xl = b / 2 - self.inset(d)
        for y in reparto(-ye, ye, n):
            self.barras += [Barra(xl, y, d, "Laterales Y"), Barra(-xl, y, d, "Laterales Y")]
        full = Rect(-b / 2, -h / 2, b / 2, h / 2)
        self._decomp = [[("Sección", [full])]]

    @property
    def designacion(self) -> str:
        return f"C{self.b:g}X{self.h:g}"

    def puntos_estribo_principal(self) -> list[tuple[float, float]]:
        ie = self.inset(self.g_esq)
        return [(-self.b / 2 + ie, -self.h / 2 + ie), (self.b / 2 - ie, self.h / 2 - ie)]


# ---------------------------------------------------------------------------
def _poligono_t(bf: float, h: float, tf: float, bw: float) -> np.ndarray:
    yf = h / 2 - tf
    return np.array([[-bw / 2, -h / 2], [bw / 2, -h / 2], [bw / 2, yf], [bf / 2, yf],
                     [bf / 2, h / 2], [-bf / 2, h / 2], [-bf / 2, yf], [-bw / 2, yf]])


class SeccionT(Seccion):
    """Ala horizontal arriba (ancho bf en X), alma hacia abajo (giro 0)."""
    tipo = TipoSeccion.T

    def __init__(self, bf: float, h: float, tf: float, bw: float, rc: float,
                 interseccion: str, esquinas: str,
                 alma: Grupo = (0, 'Ø5/8"'), ala_izquierda: Grupo = (0, 'Ø5/8"'),
                 ala_derecha: Grupo = (0, 'Ø5/8"'), ancho_alma: Grupo = (0, 'Ø5/8"'),
                 ancho_ala: Grupo = (0, 'Ø5/8"'), estribo: str = 'Ø3/8"', giro: int = 0):
        """Grupos (c/cara): alma, ala izq./der., ancho del alma y ancho del ala (c/u).
        interseccion y esquinas: diámetro de las 4 barras de la intersección y de las 6 esquinas."""
        self.bf, self.h, self.tf, self.bw = bf, h, tf, bw
        self.d_int, self.d_esq = interseccion, esquinas
        self.g_alma, self.g_izq, self.g_der = alma, ala_izquierda, ala_derecha
        self.g_aalma, self.g_aala = ancho_alma, ancho_ala
        super().__init__(rc, estribo, giro)

    def _construir(self) -> None:
        bf, h, tf, bw, rc = self.bf, self.h, self.tf, self.bw, self.rc
        self.contorno = _poligono_t(bf, h, tf, bw)
        self.nucleo = _poligono_t(bf - 2 * rc, h - 2 * rc, tf - 2 * rc, bw - 2 * rc)
        yf = h / 2 - tf
        ii, ie = self.inset(self.d_int), self.inset(self.d_esq)
        B = self.barras
        # intersección (4)
        xi, yi_top, yi_bot = bw / 2 - ii, h / 2 - ii, yf + ii
        for sx in (-1, 1):
            B += [Barra(sx * xi, yi_top, self.d_int, "Intersección"),
                  Barra(sx * xi, yi_bot, self.d_int, "Intersección")]
        # esquinas (6)
        xa, ya_top, ya_bot = bf / 2 - ie, h / 2 - ie, yf + ie
        xw, yw = bw / 2 - ie, -h / 2 + ie
        for sx in (-1, 1):
            B += [Barra(sx * xa, ya_top, self.d_esq, "Esquinas"),
                  Barra(sx * xa, ya_bot, self.d_esq, "Esquinas"),
                  Barra(sx * xw, yw, self.d_esq, "Esquinas")]
        # alma (c/cara), apoyadas en el estribo
        n, d = self.g_alma
        xl = bw / 2 - self.inset(d)
        for y in reparto(yw, yi_bot, n):
            B += [Barra(xl, y, d, "Alma"), Barra(-xl, y, d, "Alma")]
        # alas (c/cara: superior e inferior)
        for (n, d), s, nombre in ((self.g_izq, -1, "Ala izquierda"), (self.g_der, 1, "Ala derecha")):
            yt, yb = h / 2 - self.inset(d), yf + self.inset(d)
            for x in reparto(s * xi, s * xa, n):
                B += [Barra(x, yt, d, nombre), Barra(x, yb, d, nombre)]
        # ancho del alma (cara inferior)
        n, d = self.g_aalma
        y = -h / 2 + self.inset(d)
        for x in reparto(-xw, xw, n):
            B.append(Barra(x, y, d, "Ancho del alma"))
        # ancho del ala (cada extremo)
        n, d = self.g_aala
        for y in reparto(yf + self.inset(d), h / 2 - self.inset(d), n):
            B += [Barra(-xa, y, d, "Ancho del ala"), Barra(xa, y, d, "Ancho del ala")]

        ala = Rect(-bf / 2, yf, bf / 2, h / 2)
        alma_full = Rect(-bw / 2, -h / 2, bw / 2, h / 2)
        alma_rest = Rect(-bw / 2, -h / 2, bw / 2, yf)
        alas_rest = [Rect(-bf / 2, yf, -bw / 2, h / 2), Rect(bw / 2, yf, bf / 2, h / 2)]
        self._decomp = [[("Principal", [ala]), ("Secundario", [alma_rest])],
                        [("Principal", [alma_full]), ("Secundario", alas_rest)]]

    @property
    def designacion(self) -> str:
        return f"T{self.bf:g}X{self.h:g}"

    @property
    def dim_min(self) -> float:
        """Menor entre ancho y espesor del ala, ancho del alma y peralte."""
        return min(self.bf, self.tf, self.bw, self.h)

    def puntos_estribo_principal(self) -> list[tuple[float, float]]:
        bf, h, tf, bw = self.bf, self.h, self.tf, self.bw
        ie, ii = self.inset(self.d_esq), self.inset(self.d_int)
        loc = [(-bf / 2 + ie, h / 2 - tf + ie), (bf / 2 - ie, h / 2 - ie),     # ala
               (-bw / 2 + ie, -h / 2 + ie), (bw / 2 - ii, h / 2 - ii)]         # alma
        return [self._local_a_global(*p) for p in loc]


# ---------------------------------------------------------------------------
def _poligono_l(bx: float, by: float, tx: float, ty: float) -> np.ndarray:
    x0, y0 = -bx / 2, -by / 2
    return np.array([[x0, y0], [bx / 2, y0], [bx / 2, y0 + ty], [x0 + tx, y0 + ty],
                     [x0 + tx, by / 2], [x0, by / 2]])


class SeccionL(Seccion):
    """Ala X horizontal abajo y ala Y vertical a la izquierda (giro 0)."""
    tipo = TipoSeccion.L

    def __init__(self, bx: float, by: float, tx: float, ty: float, rc: float,
                 interseccion: str, esquinas: str,
                 ala_x: Grupo = (0, 'Ø5/8"'), ala_y: Grupo = (0, 'Ø5/8"'),
                 ancho_ala_x: Grupo = (0, 'Ø5/8"'), ancho_ala_y: Grupo = (0, 'Ø5/8"'),
                 estribo: str = 'Ø3/8"', giro: int = 0):
        """Convención: bx, by largos totales en X e Y; tx espesor medido en X
        (ancho del ala vertical), ty espesor medido en Y (alto del ala horizontal)."""
        self.bx, self.by, self.tx, self.ty = bx, by, tx, ty
        self.d_int, self.d_esq = interseccion, esquinas
        self.g_ax, self.g_ay, self.g_anx, self.g_any = ala_x, ala_y, ancho_ala_x, ancho_ala_y
        super().__init__(rc, estribo, giro)

    def _origen_numeracion(self) -> tuple[float, float]:
        return -self.bx / 2, -self.by / 2          # esquina exterior

    def _construir(self) -> None:
        bx, by, tx, ty, rc = self.bx, self.by, self.tx, self.ty, self.rc
        self.contorno = _poligono_l(bx, by, tx, ty)
        self.nucleo = _poligono_l(bx - 2 * rc, by - 2 * rc, tx - 2 * rc, ty - 2 * rc)
        x0, y0 = -bx / 2, -by / 2
        ii, ie = self.inset(self.d_int), self.inset(self.d_esq)
        B = self.barras
        xi0, xi1, yi0, yi1 = x0 + ii, x0 + tx - ii, y0 + ii, y0 + ty - ii
        B += [Barra(xi0, yi0, self.d_int, "Intersección"), Barra(xi1, yi0, self.d_int, "Intersección"),
              Barra(xi1, yi1, self.d_int, "Intersección"), Barra(xi0, yi1, self.d_int, "Intersección")]
        xe, ye = bx / 2 - ie, by / 2 - ie
        B += [Barra(xe, y0 + ie, self.d_esq, "Esquinas"), Barra(xe, y0 + ty - ie, self.d_esq, "Esquinas"),
              Barra(x0 + ie, ye, self.d_esq, "Esquinas"), Barra(x0 + tx - ie, ye, self.d_esq, "Esquinas")]
        n, d = self.g_ax
        ya, yb = y0 + self.inset(d), y0 + ty - self.inset(d)
        for x in reparto(xi1, xe, n):
            B += [Barra(x, ya, d, "Ala X"), Barra(x, yb, d, "Ala X")]
        n, d = self.g_ay
        xa, xb = x0 + self.inset(d), x0 + tx - self.inset(d)
        for y in reparto(yi1, ye, n):
            B += [Barra(xa, y, d, "Ala Y"), Barra(xb, y, d, "Ala Y")]
        n, d = self.g_anx
        for y in reparto(y0 + self.inset(d), y0 + ty - self.inset(d), n):
            B.append(Barra(xe, y, d, "Ancho del ala X"))
        n, d = self.g_any
        for x in reparto(x0 + self.inset(d), x0 + tx - self.inset(d), n):
            B.append(Barra(x, ye, d, "Ancho del ala Y"))

        ala_x = Rect(x0, y0, bx / 2, y0 + ty)
        ala_y = Rect(x0, y0, x0 + tx, by / 2)
        self._decomp = [[("Principal", [ala_x]), ("Secundario", [Rect(x0, y0 + ty, x0 + tx, by / 2)])],
                        [("Principal", [ala_y]), ("Secundario", [Rect(x0 + tx, y0, bx / 2, y0 + ty)])]]

    @property
    def designacion(self) -> str:
        return f"L{self.bx:g}X{self.by:g}"

    def puntos_estribo_principal(self) -> list[tuple[float, float]]:
        bx, by, tx, ty = self.bx, self.by, self.tx, self.ty
        ie, ii = self.inset(self.d_esq), self.inset(self.d_int)
        x0, y0 = -bx / 2, -by / 2
        loc = [(x0 + ii, y0 + ii), (bx / 2 - ie, y0 + ty - ie),      # ala X
               (x0 + ii, y0 + ii), (x0 + tx - ie, by / 2 - ie)]      # ala Y
        return [self._local_a_global(*p) for p in loc]


# ---------------------------------------------------------------------------
class SeccionCircular(Seccion):
    tipo = TipoSeccion.CIRCULAR
    N_LADOS = 180       # solo para dibujo y numeración

    def __init__(self, D: float, rc: float, barras_1: Grupo,
                 barras_2: Grupo = (0, 'Ø5/8"'), estribo: str = 'Ø3/8"'):
        self.D = D
        self.g1, self.g2 = barras_1, barras_2
        super().__init__(rc, estribo, 0)

    def _construir(self) -> None:
        D, rc = self.D, self.rc
        t = np.linspace(0, 2 * np.pi, self.N_LADOS, endpoint=False)
        self.contorno = np.column_stack([D / 2 * np.cos(t), D / 2 * np.sin(t)])
        r = D / 2 - rc
        self.nucleo = np.column_stack([r * np.cos(t), r * np.sin(t)])
        (n1, d1), (n2, d2) = self.g1, self.g2
        n = n1 + n2
        # todas las barras en un mismo radio, con el diámetro mayor
        mayor = max(acero(d1).db, acero(d2).db if n2 else 0.0)
        rb = D / 2 - rc - self.de - mayor / 2
        for k in range(n):
            # desde +x antihorario; los diámetros 2 se intercalan de forma uniforme
            es2 = n2 > 0 and math.floor((k + 1) * n2 / n) > math.floor(k * n2 / n)
            ang = 2 * math.pi * k / n
            self.barras.append(Barra(rb * math.cos(ang), rb * math.sin(ang), d2 if es2 else d1,
                                     "Diámetro 2" if es2 else "Diámetro 1"))
        full = Rect(-D / 2, -D / 2, D / 2, D / 2)
        self._decomp = [[("Sección", [full])]]

    @property
    def es_circular(self) -> bool:
        return True

    @property
    def ag(self) -> float:
        return math.pi * self.D ** 2 / 4

    @property
    def centroide(self) -> tuple[float, float]:
        return 0.0, 0.0

    @property
    def ach(self) -> float:
        return math.pi * (self.D - 2 * self.rc) ** 2 / 4

    @property
    def dc(self) -> float:
        return self.D - 2 * self.rc

    @property
    def ix(self) -> float:
        return math.pi * self.D ** 4 / 64

    iy = ix

    @property
    def dx(self) -> float:
        return 0.8 * self.D

    dy = dx

    @property
    def dim_min(self) -> float:
        return self.D

    dim_max = dim_min

    def rects_corte(self, direccion: str) -> list[RectCorte]:
        r = RectCorte("Sección", [Rect(-self.D / 2, -self.D / 2, self.D / 2, self.D / 2)], direccion)
        return [r]

    @property
    def designacion(self) -> str:
        return f"D{self.D:g}"

    def puntos_estribo_principal(self) -> list[tuple[float, float]]:
        return []
