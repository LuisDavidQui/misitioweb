# -*- coding: utf-8 -*-
"""
===============================================================================
 HidroCanal Pro 1.0 — Cálculo, diseño y simulación de canales a superficie libre
-------------------------------------------------------------------------------
 Dependencias:  pip install numpy matplotlib     (tkinter viene con Python)
 Ejecución:     python hidrocanal.py
 Unidades:      SI (m, s) o Inglés (ft, s). Cambiar el sistema NO convierte los
                valores ya escritos en las casillas.
-------------------------------------------------------------------------------
 Leyes: Chézy, Manning, Ganguillet-Kutter, Bazin, Strickler, Pavlovskii,
        Agroskin, Darcy-Weisbach/Colebrook, Kozeny-Carman (medio poroso),
        ley potencial personalizada.
 Nota sobre "Kozeny": la referencia original (Kozeny 1927 / Carman 1937) es
 flujo en MEDIO POROSO, no flujo a superficie libre. Se incluye para lechos
 granulares permeables (escollera, gaviones, drenes) y se avisa si Re_p > 10.
 Si tu cátedra usa otra forma llamada "Kozeny", introdúcela en la ley
 personalizada V = K R^a S^b.
===============================================================================
"""
import math, io, base64, csv, os, webbrowser, datetime
import tkinter as tk
from tkinter import ttk, filedialog, messagebox
import numpy as np
import matplotlib
matplotlib.use("TkAgg")
from matplotlib.figure import Figure
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.backends.backend_tkagg import FigureCanvasTkAgg, NavigationToolbar2Tk

FT = 0.3048

# ============================ UNIDADES ======================================
class Units:
    def __init__(self): self.system = "SI"
    @property
    def g(self):  return 9.80665 if self.system == "SI" else 32.174
    @property
    def kn(self): return 1.0 if self.system == "SI" else 1.4859
    @property
    def nu(self): return 1.0e-6 if self.system == "SI" else 1.076e-5
    @property
    def L(self):  return "m" if self.system == "SI" else "ft"
    @property
    def Q(self):  return "m³/s" if self.system == "SI" else "ft³/s"
    @property
    def V(self):  return "m/s" if self.system == "SI" else "ft/s"
    @property
    def fac(self): return 1.0 if self.system == "SI" else FT
    def to_m(self, x): return x * self.fac
U = Units()

# ============================ GEOMETRÍA =====================================
class Geom:
    kind, label, fields = "base", "Base", []
    def __init__(self, **p): self.p = {k: float(v) for k, v in p.items()}
    def A(self, y): raise NotImplementedError
    def P(self, y): raise NotImplementedError
    def T(self, y): raise NotImplementedError
    def w(self, e): raise NotImplementedError          # ancho a la altura e
    def R(self, y):
        P = self.P(y); return self.A(y) / P if P > 1e-12 else 0.0
    def Dh(self, y):
        T = self.T(y); return self.A(y) / T if T > 1e-12 else 0.0
    def ymax(self): return 1e6
    def moment(self, y):                               # ∫(y-e)w(e)de  (Simpson)
        if y <= 0: return 0.0
        n, h, s = 200, y / 200.0, 0.0
        for i in range(n + 1):
            e = i * h
            wt = 1 if i in (0, n) else (4 if i % 2 else 2)
            s += wt * (y - e) * self.w(e)
        return s * h / 3.0
    def desc(self): return "  ".join(f"{k}={v:g}" for k, v in self.p.items())

class Rect(Geom):
    kind, label = "rect", "Rectangular"
    fields = [("b", "b (fondo)", 2.0)]
    def A(self, y): return self.p["b"] * max(y, 0.0)
    def P(self, y): return self.p["b"] + 2 * max(y, 0.0)
    def T(self, y): return self.p["b"]
    def w(self, e): return self.p["b"]
    def moment(self, y): return self.p["b"] * y * y / 2

class Trap(Geom):
    kind, label = "trap", "Trapezoidal"
    fields = [("b", "b (fondo)", 2.0), ("z", "z talud H:V", 1.5)]
    def A(self, y): y = max(y, 0.0); return (self.p["b"] + self.p["z"] * y) * y
    def P(self, y): y = max(y, 0.0); return self.p["b"] + 2 * y * math.sqrt(1 + self.p["z"] ** 2)
    def T(self, y): y = max(y, 0.0); return self.p["b"] + 2 * self.p["z"] * y
    def w(self, e): return self.p["b"] + 2 * self.p["z"] * e
    def moment(self, y): return self.p["b"] * y * y / 2 + self.p["z"] * y ** 3 / 3

class Tri(Geom):
    kind, label = "tri", "Triangular"
    fields = [("z", "z talud H:V", 1.0)]
    def A(self, y): y = max(y, 0.0); return self.p["z"] * y * y
    def P(self, y): y = max(y, 0.0); return 2 * y * math.sqrt(1 + self.p["z"] ** 2)
    def T(self, y): y = max(y, 0.0); return 2 * self.p["z"] * y
    def w(self, e): return 2 * self.p["z"] * e
    def moment(self, y): return self.p["z"] * y ** 3 / 3

class Circ(Geom):
    kind, label = "circ", "Circular cerrada (tubería)"
    fields = [("D", "D (diámetro)", 1.0)]
    def theta(self, y):
        D = self.p["D"]; y = min(max(y, 0.0), D)
        return 2 * math.acos(max(-1.0, min(1.0, 1 - 2 * y / D)))
    def A(self, y):
        D = self.p["D"]; t = self.theta(y); return D * D / 8 * (t - math.sin(t))
    def P(self, y): return self.p["D"] * self.theta(y) / 2
    def T(self, y): return max(self.p["D"] * math.sin(self.theta(y) / 2), 1e-12)
    def w(self, e):
        r = self.p["D"] / 2; return 2 * math.sqrt(max(0.0, 2 * r * e - e * e))
    def ymax(self): return self.p["D"]

class Parab(Geom):
    kind, label = "parab", "Parabólica (y = k x²)"
    fields = [("k", "k  (y = k x²)", 1.0)]
    def T(self, y): y = max(y, 0.0); return 2 * math.sqrt(y / self.p["k"])
    def A(self, y): y = max(y, 0.0); return 2 / 3 * self.T(y) * y
    def P(self, y):
        y = max(y, 1e-12); k = self.p["k"]; x = self.T(y) / 2
        return x * math.sqrt(1 + 4 * k * k * x * x) + math.asinh(2 * k * x) / (2 * k)
    def w(self, e): return 2 * math.sqrt(max(e, 0.0) / self.p["k"])
    def moment(self, y): return (8 / 15) * max(y, 0.0) ** 2.5 / math.sqrt(self.p["k"])

SECTIONS = {c.kind: c for c in (Rect, Trap, Tri, Circ, Parab)}

# ====================== LEYES DE RESISTENCIA ================================
N_ROWS = [  # n de Manning (Chow 1959; Sturm 2010) — valores orientativos
    ("Concreto, acabado fino", 0.011, 0.012, 0.014),
    ("Concreto, acabado ordinario", 0.012, 0.013, 0.015),
    ("Concreto sin acabar / encofrado rugoso", 0.013, 0.014, 0.017),
    ("Ladrillo vitrificado / arcilla (alcantarilla)", 0.010, 0.013, 0.015),
    ("PVC / PEAD (tubería plástica)", 0.009, 0.010, 0.011),
    ("Hierro fundido / acero liso", 0.011, 0.013, 0.014),
    ("Metal corrugado (CMP)", 0.021, 0.024, 0.030),
    ("Madera cepillada", 0.010, 0.012, 0.014),
    ("Mampostería de piedra cementada", 0.017, 0.025, 0.030),
    ("Mampostería de piedra seca (rubble)", 0.023, 0.032, 0.035),
    ("Asfalto", 0.013, 0.015, 0.016),
    ("Canal en tierra, limpio y recto", 0.018, 0.022, 0.025),
    ("Canal en tierra, sinuoso / con grava", 0.023, 0.027, 0.033),
    ("Canal excavado en roca, uniforme", 0.025, 0.035, 0.040),
    ("Canal en roca, irregular / voladura", 0.035, 0.045, 0.050),
    ("Fondo de grava (d50 ≈ 20 mm)", 0.022, 0.026, 0.032),
    ("Escollera (riprap)", 0.030, 0.035, 0.045),
    ("Gaviones", 0.024, 0.028, 0.035),
    ("Canal con maleza densa / vegetación rígida", 0.050, 0.080, 0.120),
    ("Río limpio, recto, sin pozas", 0.025, 0.030, 0.033),
    ("Río con piedras y maleza", 0.030, 0.035, 0.045),
    ("Planicie de inundación, pasto", 0.025, 0.030, 0.035),
    ("Planicie de inundación, matorral denso", 0.070, 0.100, 0.160),
]

class Law:
    key, author, year = "base", "—", "—"
    params = [("n", "n", 0.013)]
    cols, rows, pick = ("Material", "mín", "normal", "máx"), [], 2
    formula, note = r"$V=C\sqrt{RS}$", ""
    S_dep = False
    def C(self, R, S, p): raise NotImplementedError
    def Q(self, g, y, S, p):
        A, P = g.A(y), g.P(y)
        if A <= 0 or P <= 0 or S <= 0: return 0.0
        R = A / P
        return A * self.C(R, S, p) * math.sqrt(R * S)
    def Sf(self, g, y, Q, p):
        A, R = g.A(y), g.R(y)
        if A <= 0 or Q <= 0: return 1e9
        if not self.S_dep:
            C = self.C(R, 1.0, p)
            return (Q / (A * C * math.sqrt(R))) ** 2
        lo, hi = 1e-12, 10.0
        for _ in range(70):
            m = math.sqrt(lo * hi)
            if self.Q(g, y, m, p) < Q: lo = m
            else: hi = m
        return math.sqrt(lo * hi)
    def extra(self, g, y, Q, S, p): return {}

class Chezy(Law):
    key, author, year = "chezy", "Antoine de Chézy", "1769"
    params = [("C", "C (L^½/s)", 60.0)]
    formula = r"$V=C\sqrt{R\,S_0}\ ,\qquad Q=A\,C\sqrt{R\,S_0}$"
    cols = ("Superficie (orientativo, R ≈ 1 m)", "C mín", "C típico", "C máx")
    rows = [("Cemento pulido / madera cepillada", 80, 90, 100),
            ("Concreto", 65, 75, 85), ("Ladrillo / mampostería fina", 55, 65, 75),
            ("Mampostería de piedra", 40, 50, 60), ("Canal en tierra limpio", 35, 45, 55),
            ("Canal en tierra con maleza", 20, 27, 35), ("Roca / escollera", 20, 28, 35),
            ("Río natural", 25, 33, 40)]
    note = ("Chézy NO fija C: la tabla es sólo orientativa para R≈1 m. C tiene dimensiones "
            "L^½/T (depende del sistema de unidades) y varía con R, la rugosidad y Re. "
            "Manning, Kutter, Bazin, Pavlovskii y Agroskin son formas de estimar C.")
    def C(self, R, S, p): return p["C"]

class Manning(Law):
    key, author, year = "manning", "R. Manning (Gauckler)", "1889 (1867)"
    params = [("n", "n (s/m^⅓)", 0.013)]
    formula = r"$V=\frac{k_n}{n}R^{2/3}S_0^{1/2}\ ,\qquad C=\frac{k_n\,R^{1/6}}{n}$"
    cols, rows, pick = ("Superficie / material", "n mín", "n normal", "n máx"), N_ROWS, 2
    note = ("k_n = 1.000 (SI) y 1.4859 (inglés) = (3.28084)^⅓, porque [n]=T/L^⅓. "
            "Válida en turbulencia rugosa; no aplica en régimen laminar ni en secciones "
            "compuestas sin subdivisión. Valores típicos: Chow (1959), Sturm (2010).")
    def C(self, R, S, p): return U.kn * R ** (1 / 6) / p["n"]

class Kutter(Law):
    key, author, year = "kutter", "Ganguillet & Kutter", "1869"
    params = [("N", "N de Kutter", 0.013)]
    formula = (r"$C=\frac{23+\frac{0.00155}{S}+\frac{1}{N}}"
               r"{1+\left(23+\frac{0.00155}{S}\right)\frac{N}{\sqrt{R}}}$")
    cols = ("Superficie / material", "N típico")
    rows = [("Madera cepillada / cemento pulido", 0.010), ("Estuco / cemento liso", 0.011),
            ("Concreto / madera sin cepillar", 0.012), ("Ladrillo / mampostería fina", 0.013),
            ("Mampostería de piedra", 0.015), ("Canal en tierra, buen estado", 0.017),
            ("Canal en tierra con grava", 0.020), ("Canal con maleza", 0.0225),
            ("Río recto y limpio", 0.025), ("Río con piedras/maleza", 0.030),
            ("Planicie de inundación", 0.035), ("Río muy obstruido", 0.040)]
    pick = 1; S_dep = True
    note = ("Forma SI mostrada. En inglés: 23→41.65, 0.00155→0.00281, 1/N→1.811/N. "
            "N ≈ n de Manning pero no idénticos. La dependencia de C con S es un artificio "
            "de ajuste (datos del Rin y Mississippi) sin base física: hoy es histórica. "
            "Rango de uso razonable: 0.1 < R < 3 m, 1e-4 < S < 1e-2.")
    def C(self, R, S, p):
        S = max(S, 1e-9); N = p["N"]
        if U.system == "SI": a, b = 23.0, 0.00155
        else: a, b = 41.65, 0.00281
        k = 1.0 / N if U.system == "SI" else 1.811 / N
        return (a + b / S + k) / (1 + (a + b / S) * N / math.sqrt(R))

class Bazin(Law):
    key, author, year = "bazin", "Henri Bazin", "1897"
    params = [("m", "m de Bazin", 0.46)]
    formula = r"$C=\frac{87}{1+\frac{m}{\sqrt{R}}}\ \mathrm{(SI)}\ ,\qquad C=\frac{157.6}{1+\frac{m}{\sqrt{R}}}\ \mathrm{(ft)}$"
    cols = ("Clase de superficie", "m")
    rows = [("Cemento pulido / madera cepillada", 0.06),
            ("Madera sin cepillar, ladrillo, concreto fino", 0.16),
            ("Mampostería de piedra", 0.46), ("Canal en tierra ordinario", 0.85),
            ("Tierra con grava o maleza ligera", 1.30),
            ("Tierra muy rugosa, maleza densa, ríos con piedra", 1.75)]
    pick = 1
    note = ("Sólo 6 clases: es su limitación. No depende de S. Buen comportamiento en "
            "canales de laboratorio y revestidos; 87/√0.3048 = 157.6 explica el cambio de unidades.")
    def C(self, R, S, p):
        k = 87.0 if U.system == "SI" else 157.6
        return k / (1 + p["m"] / math.sqrt(R))

class Strickler(Law):
    key, author, year = "strickler", "A. Strickler", "1923"
    params = [("kst", "k_st (L^⅓/s)", 77.0)]
    formula = r"$V=k_{st}R^{2/3}S_0^{1/2}\ ,\qquad k_{st}=\frac{k_n}{n}\ ,\qquad n\approx\frac{d_{50}^{1/6}}{21.1}$"
    cols = ("Superficie / lecho", "k_st típico")
    rows = [("Concreto / cemento", 80), ("Madera cepillada", 85), ("PVC", 100),
            ("Mampostería", 45), ("Canal en tierra limpio", 45), ("Grava d50=2 mm", 55),
            ("Grava d50=20 mm", 38), ("Escollera d50=200 mm", 26), ("Río natural", 33),
            ("Maleza densa", 12)]
    pick = 1
    note = ("Es Manning escrito al revés (k_st = 1/n en SI). La relación n = d50^{1/6}/21.1 "
            "(d50 en m) es el puente físico entre rugosidad granular y el exponente 1/6.")
    def C(self, R, S, p): return p["kst"] * R ** (1 / 6)

class Pavlovskii(Law):
    key, author, year = "pavlovskii", "N. N. Pavlovskii", "1925"
    params = [("n", "n (tipo Manning)", 0.013)]
    formula = (r"$C=\frac{1}{n}R^{\,y}\ ,\qquad "
               r"y=2.5\sqrt{n}-0.13-0.75\sqrt{R}\left(\sqrt{n}-0.10\right)$")
    cols, rows, pick = ("Superficie / material", "n mín", "n normal", "n máx"), N_ROWS, 2
    note = ("Generaliza Manning (que es el caso y = 1/6). Simplificaciones: y ≈ 1.5√n para "
            "R < 1 m; y ≈ 1.3√n para R > 1 m. El exponente y y R se evalúan en SI (R en m).")
    def C(self, R, S, p):
        n = p["n"]; Rm = U.to_m(R); s = math.sqrt(n)
        y = 2.5 * s - 0.13 - 0.75 * math.sqrt(Rm) * (s - 0.10)
        y = max(0.05, min(0.5, y))
        c = Rm ** y / n
        return c if U.system == "SI" else c / math.sqrt(FT)

class Agroskin(Law):
    key, author, year = "agroskin", "I. I. Agroskin", "≈1950"
    params = [("n", "n (tipo Manning)", 0.013)]
    formula = r"$C=\frac{1}{n}+17.72\,\mathrm{log}_{10}R\quad (R\ \mathrm{en\ m})$"
    cols, rows, pick = ("Superficie / material", "n mín", "n normal", "n máx"), N_ROWS, 2
    note = ("Forma logarítmica coherente con la ley de pared rugosa; muy usada en la escuela "
            "rusa. Se evalúa en SI y luego se convierte C al sistema activo (C_ft = C_m/√0.3048).")
    def C(self, R, S, p):
        c = 1 / p["n"] + 17.72 * math.log10(max(U.to_m(R), 1e-6))
        return c if U.system == "SI" else c / math.sqrt(FT)

class Darcy(Law):
    key, author, year = "darcy", "Darcy–Weisbach / Colebrook–White", "1845 / 1939"
    params = [("ks", "k_s (mm)", 1.0)]
    formula = (r"$V=\sqrt{\frac{8gRS}{f}}\ ,\qquad "
               r"\frac{1}{\sqrt{f}}=-2\,\mathrm{log}_{10}\left(\frac{k_s}{14.8R}+\frac{2.51}{Re\sqrt{f}}\right)$")
    cols = ("Material", "k_s mín (mm)", "k_s típico (mm)", "k_s máx (mm)")
    rows = [("PVC / PEAD", 0.0015, 0.007, 0.01), ("Acero comercial", 0.03, 0.045, 0.09),
            ("Hierro fundido", 0.15, 0.26, 0.5), ("Concreto acabado", 0.3, 0.6, 1.0),
            ("Concreto ordinario", 1.0, 2.0, 3.0), ("Mampostería", 3.0, 6.0, 10.0),
            ("Canal en tierra", 5.0, 20.0, 50.0), ("Canal con grava", 20.0, 50.0, 100.0),
            ("Escollera", 100.0, 200.0, 300.0), ("Río natural", 50.0, 150.0, 300.0)]
    note = ("Método racional: Re = 4RV/ν, D_h = 4R, C = √(8g/f). Laminar: f = 96/Re "
            "(canal ancho). Es el único que cubre laminar, transición y turbulento; "
            "k_s se introduce SIEMPRE en mm. Se resuelve Colebrook iterativamente.")
    def _f(self, Rm, Vm, ks):
        Re = max(4 * Rm * Vm / 1.0e-6, 1e-3)
        if Re < 2000: return 96 / Re, Re
        f = 0.02
        for _ in range(60):
            rhs = -2 * math.log10(ks / (14.8 * Rm) + 2.51 / (Re * math.sqrt(f)))
            fn = 1 / rhs ** 2
            if abs(fn - f) < 1e-11: f = fn; break
            f = 0.5 * f + 0.5 * fn
        return f, Re
    def Q(self, g, y, S, p):
        A, R = g.A(y), g.R(y)
        if A <= 0 or R <= 0 or S <= 0: return 0.0
        fac = U.fac; Rm, Am, ks = R * fac, A * fac ** 2, p["ks"] / 1000.0
        V = math.sqrt(8 * 9.80665 * Rm * S / 0.03)
        for _ in range(80):
            f, Re = self._f(Rm, V, ks)
            Vn = math.sqrt(8 * 9.80665 * Rm * S / f)
            if abs(Vn - V) < 1e-10: V = Vn; break
            V = 0.5 * V + 0.5 * Vn
        return Am * V / fac ** 3
    def Sf(self, g, y, Q, p):
        A, R = g.A(y), g.R(y)
        if A <= 0: return 1e9
        fac = U.fac; Rm, Vm, ks = R * fac, (Q / A) * fac, p["ks"] / 1000.0
        f, Re = self._f(Rm, Vm, ks)
        return f * Vm ** 2 / (8 * 9.80665 * Rm)
    def extra(self, g, y, Q, S, p):
        A, R = g.A(y), g.R(y)
        if A <= 0: return {}
        fac = U.fac; Vm, Rm = (Q / A) * fac, R * fac
        f, Re = self._f(Rm, Vm, p["ks"] / 1000.0)
        return {"f": f, "Re": Re / 1.0, "C": math.sqrt(8 * U.g / f)}

class Kozeny(Law):
    key, author, year = "kozeny", "J. Kozeny / P. C. Carman", "1927 / 1937"
    params = [("k", "k (m²)", 1e-7), ("d", "d50 (mm)", 10.0)]
    formula = (r"$v_D=\frac{g}{\nu}\,\frac{\varepsilon^3}{k_0S_0^2(1-\varepsilon)^2}\,i"
               r"=\frac{g}{\nu}k\,i\ ,\qquad k=\frac{d^2\varepsilon^3}{180(1-\varepsilon)^2}$")
    cols = ("Medio granular", "d50 (mm)", "ε", "k0", "k (m²)")
    rows = [("Arena fina", 0.2, 0.40, 5, 3.95e-11), ("Arena media", 0.5, 0.40, 5, 2.47e-10),
            ("Arena gruesa", 2.0, 0.38, 5, 3.17e-9), ("Grava fina", 5.0, 0.40, 5, 2.47e-8),
            ("Grava", 10.0, 0.40, 5, 9.88e-8), ("Grava gruesa", 40.0, 0.42, 5, 1.85e-6),
            ("Escollera / gavión", 200.0, 0.45, 5, 6.69e-5)]
    pick = 4
    note = ("¡OJO! Kozeny–Carman es flujo LAMINAR en MEDIO POROSO (v_D = caudal específico de "
            "Darcy, i = gradiente). Aquí se aplica al área como lecho permeable (escollera, "
            "gaviones, drenes), NO a flujo a superficie libre. Validez Re_p = v_D·d/ν ≲ 1–10; "
            "si se excede, el programa avisa y debe usarse Ergun/Forchheimer. La sección "
            "'personalizada' permite cualquier otra variante atribuida a Kozeny.")
    def Q(self, g, y, S, p):
        A = g.A(y)
        if A <= 0 or S <= 0: return 0.0
        fac = U.fac
        return (A * fac ** 2) * (9.80665 / 1e-6) * p["k"] * S / fac ** 3
    def Sf(self, g, y, Q, p):
        A = g.A(y)
        if A <= 0: return 1e9
        fac = U.fac; v = (Q * fac ** 3) / (A * fac ** 2)
        return v * 1e-6 / (9.80665 * p["k"])
    def extra(self, g, y, Q, S, p):
        A = g.A(y)
        if A <= 0: return {}
        fac = U.fac; v = (Q * fac ** 3) / (A * fac ** 2)
        return {"v_Darcy (m/s)": v, "Re_p": v * (p["d"] / 1000) / 1e-6,
                "K (m/s)": 9.80665 / 1e-6 * p["k"]}

class Custom(Law):
    key, author, year = "custom", "Ley potencial personalizada", "editable"
    params = [("K", "K", 77.0), ("a", "a (exp. R)", 0.6667), ("b", "b (exp. S)", 0.5)]
    formula = r"$V=K\,R^{a}\,S^{b}$"
    cols = ("Ley equivalente", "K (SI)", "a", "b")
    rows = [("Manning n=0.013 (R^⅔ S^½)", 76.92, 0.6667, 0.5),
            ("Chézy C=60 (R^½ S^½)", 60.0, 0.5, 0.5),
            ("Laminar superficial (R² S)", 3.27e6, 2.0, 1.0),
            ("Pavlovskii n=0.013, y≈0.148", 76.92, 0.148 + 0.5, 0.5)]
    pick = 1
    note = ("Escribe aquí cualquier autor no listado (variantes de Kozeny, Powell, Agroskin "
            "modificado, etc.). K se usa en el sistema activo: cuidado con las dimensiones. "
            "Nota: la tabla lista K·R^a con a ya sumado ½ cuando la ley se escribe como C·√(RS).")
    def C(self, R, S, p): return p["K"] * R ** (p["a"] - 0.5) * max(S, 1e-12) ** (p["b"] - 0.5)
    def Q(self, g, y, S, p):
        A, R = g.A(y), g.R(y)
        if A <= 0 or S <= 0: return 0.0
        return A * p["K"] * R ** p["a"] * S ** p["b"]
    def Sf(self, g, y, Q, p):
        A, R = g.A(y), g.R(y)
        if A <= 0 or Q <= 0: return 1e9
        return (Q / (A * p["K"] * R ** p["a"])) ** (1 / p["b"])

LAWS = {c.key: c() for c in (Chezy, Manning, Kutter, Bazin, Strickler, Pavlovskii,
                             Agroskin, Darcy, Kozeny, Custom)}
LAW_ORDER = ["chezy", "manning", "kutter", "bazin", "strickler", "pavlovskii",
             "agroskin", "darcy", "kozeny", "custom"]

# ============================ NÚMEROS =======================================
def bisect(f, a, b, tol=1e-11, maxit=200):
    fa, fb = f(a), f(b)
    if fa == 0: return a
    if fb == 0: return b
    if fa * fb > 0: return None
    for _ in range(maxit):
        m = 0.5 * (a + b); fm = f(m)
        if fm == 0 or (b - a) <= tol * max(1.0, abs(m)): return m
        if (fa < 0) != (fm < 0): b, fb = m, fm
        else: a, fa = m, fm
    return 0.5 * (a + b)

def scan_roots(f, ys):
    roots, y0, f0 = [], float(ys[0]), None
    f0 = f(y0)
    for y in ys[1:]:
        y = float(y); fy = f(y)
        if f0 == 0.0: roots.append(y0)
        elif f0 * fy < 0:
            r = bisect(f, y0, y)
            if r is not None: roots.append(r)
        y0, f0 = y, fy
    return roots

# ============================ HIDRÁULICA ====================================
def energy(g, y, Q, alpha, cos):
    A = g.A(y)
    return y * cos + (alpha * Q * Q / (2 * U.g * A * A) if A > 1e-12 else 1e12)

def froude2(g, y, Q, alpha, cos):
    A, T = g.A(y), g.T(y)
    if A <= 1e-12: return 1e12
    return alpha * Q * Q * T / (U.g * A ** 3 * cos)

def momentum(g, y, Q):
    A = g.A(y)
    return g.moment(y) + (Q * Q / (U.g * A) if A > 1e-12 else 1e12)

def normal_depths(g, law, p, Q, S, n=800):
    if S <= 0 or Q <= 0: return []
    f = lambda y: law.Q(g, y, S, p) - Q
    if isinstance(g, Circ):
        D = g.p["D"]; ys = np.linspace(1e-6 * D, D * (1 - 1e-9), n)
    else:
        hi = 1.0
        for _ in range(80):
            if law.Q(g, hi, S, p) >= Q: break
            hi *= 2
        ys = np.geomspace(hi * 1e-6, hi, n)
    return scan_roots(f, ys)

def critical_depths(g, Q, alpha, cos, n=800):
    if Q <= 0: return []
    f = lambda y: froude2(g, y, Q, alpha, cos) - 1.0
    if isinstance(g, Circ):
        D = g.p["D"]; ys = np.linspace(1e-6 * D, D * (1 - 1e-9), n)
    else:
        hi = 1.0
        for _ in range(80):
            if f(hi) <= 0: break
            hi *= 2
        ys = np.geomspace(hi * 1e-6, hi, n)
    return scan_roots(f, ys)

def branch_roots(func, E0, yc, g):
    """Raíces a ambos lados del mínimo (alternos / conjugados)."""
    out = []
    f = lambda y: func(y) - E0
    lo = max(yc * 1e-7, 1e-8)
    if f(lo) > 0 > f(yc):
        r = bisect(f, lo, yc)
        if r: out.append(("supercrítico (rápido)", r))
    if isinstance(g, Circ):
        hi = g.p["D"] * (1 - 1e-9)
    else:
        hi = max(2 * yc, 1.0)
        for _ in range(60):
            if f(hi) > 0: break
            hi *= 1.6
    if f(yc) < 0 < f(hi):
        r = bisect(f, yc, hi)
        if r: out.append(("subcrítico (tranquilo)", r))
    return out

PROFILES = {
    "M1": "Remanso sobre pendiente suave (embalse, azud aguas abajo).",
    "M2": "Abatimiento sobre pendiente suave (caída libre, ensanche).",
    "M3": "Supercrítico bajo yc en pendiente suave (salida de compuerta → salto).",
    "S1": "Subcrítico sobre yc en pendiente fuerte (salto aguas arriba, embalse).",
    "S2": "Supercrítico entre yc y yn en pendiente fuerte (entrada a canal fuerte).",
    "S3": "Supercrítico bajo yn en pendiente fuerte (cambio a pendiente más fuerte).",
    "C1": "Pendiente crítica, y > yc (perfil casi horizontal).",
    "C3": "Pendiente crítica, y < yc.",
    "H2": "Fondo horizontal, y > yc (abatimiento).",
    "H3": "Fondo horizontal, y < yc (creciente hacia el salto).",
    "A2": "Pendiente adversa, y > yc.",
    "A3": "Pendiente adversa, y < yc.",
}

def classify(S0, yn, yc, y):
    if abs(S0) < 1e-12: letter = "H"
    elif S0 < 0: letter = "A"
    elif yn is None: letter = "?"
    elif abs(yn - yc) <= 0.01 * yc: letter = "C"
    elif yn > yc: letter = "M"
    else: letter = "S"
    if letter in ("H", "A", "?"):
        zone = 2 if y > yc else 3
    else:
        hi, lo = max(yn, yc), min(yn, yc)
        zone = 1 if y > hi else (3 if y < lo else 2)
    name = f"{letter}{zone}"
    return letter, zone, name, PROFILES.get(name, "Perfil no catalogado.")

def gvf(g, law, p, Q, S0, y0, alpha, cos, L, direction="auto", nmax=6000):
    Fr0 = math.sqrt(froude2(g, y0, Q, alpha, cos))
    sign = (-1 if Fr0 < 1 else 1) if direction == "auto" else (-1 if direction == "up" else 1)
    ytop = g.ymax()
    nds = normal_depths(g, law, p, Q, S0) if S0 > 0 else []
    yn = nds[0] if nds else None
    def d(y):
        if y <= 1e-9 or y >= ytop: return None
        A = g.A(y)
        if A <= 0: return None
        den = 1 - froude2(g, y, Q, alpha, cos)
        if abs(den) < 0.02: return None
        return (S0 - law.Sf(g, y, Q, p)) / den
    xs, ys, flags = [0.0], [y0], []
    x, y = 0.0, y0
    base = L / 300.0
    for _ in range(nmax):
        k1 = d(y)
        if k1 is None:
            flags.append("Fin: cercanía al régimen crítico (posible salto) o límite geométrico."); break
        dx = sign * max(min(base, 0.03 * max(y, 1e-6) / max(abs(k1), 1e-9)), L / 20000.0)
        k2 = d(y + 0.5 * dx * k1); k3 = d(y + 0.5 * dx * k2) if k2 else None
        k4 = d(y + dx * k3) if k3 else None
        if None in (k2, k3, k4):
            flags.append("Fin: paso rechazado cerca del control crítico."); break
        yn_ = y + dx / 6 * (k1 + 2 * k2 + 2 * k3 + k4)
        x += dx
        if yn_ <= 1e-6: flags.append("Fin: sección seca (y→0)."); break
        if isinstance(g, Circ) and yn_ >= 0.995 * g.p["D"]:
            flags.append("⛔ Fin: el conducto se llena → flujo a presión (modelo inválido)."); break
        y = yn_
        xs.append(x); ys.append(y)
        if abs(x) >= L: flags.append("Longitud solicitada alcanzada."); break
        if yn and abs(y - yn) < 0.003 * yn:
            flags.append("Fin: aproximación asintótica al tirante normal."); break
    return np.array(xs), np.array(ys), flags, yn, Fr0

# ---------------------------- Análisis completo ----------------------------
def analyze(g, law, p, mode, Q, y, S0, alpha):
    cos = 1 / math.sqrt(1 + S0 * S0)
    r = dict(g=g, law=law, p=p, S0=S0, alpha=alpha, cos=cos, alerts=[], mode=mode)
    closed = isinstance(g, Circ)
    if mode == "yQ":
        Q = law.Q(g, y, S0, p)
    elif mode == "Qy":
        nds = normal_depths(g, law, p, Q, S0)
        if not nds:
            r["error"] = ("No existe tirante normal: revisa S0>0 y que Q sea menor que la "
                          "capacidad a superficie libre (en circular Q_max ≈ 0.938 D).")
            r["alerts"].append(("red", r["error"])); return r
        y = nds[0]
    r["Q"], r["y"] = Q, y
    A, P, R, T, Dh = g.A(y), g.P(y), g.R(y), g.T(y), g.Dh(y)
    V = Q / A if A > 0 else 0.0
    Fr2 = froude2(g, y, Q, alpha, cos); Fr = math.sqrt(Fr2)
    E = energy(g, y, Q, alpha, cos)
    Sf = law.Sf(g, y, Q, p)
    nds = normal_depths(g, law, p, Q, S0) if S0 > 0 else []
    cds = critical_depths(g, Q, alpha, cos)
    yc = cds[0] if cds else None
    yn = nds[0] if nds else None
    r.update(A=A, P=P, R=R, T=T, Dh=Dh, V=V, Fr=Fr, E=E, Sf=Sf,
             yn_list=nds, yc_list=cds, yc=yc, yn=yn,
             K=Q / math.sqrt(Sf) if Sf > 0 else 0.0,
             Z=A * math.sqrt(Dh) if Dh > 0 else 0.0,
             tau0=1000 * 9.80665 * U.to_m(R) * Sf,
             Re=4 * U.to_m(R) * (V * U.fac) / 1e-6,
             regime=("Subcrítico (tranquilo)" if Fr < 0.99 else
                     "Crítico" if Fr <= 1.01 else "Supercrítico (rápido)"))
    r["extra"] = law.extra(g, y, Q, S0, p)
    if yc:
        r["Emin"] = energy(g, yc, Q, alpha, cos)
        r["Sc"] = law.Sf(g, yc, Q, p)
        r["alt"] = branch_roots(lambda t: energy(g, t, Q, alpha, cos), E, yc, g)
        r["conj"] = branch_roots(lambda t: momentum(g, t, Q), momentum(g, y, Q), yc, g)
        r["M"] = momentum(g, y, Q)
        letter, zone, name, desc = classify(S0, yn, yc, y)
        r.update(slope=letter, zone=zone, profile=name, profile_desc=desc)
    if closed:
        D = g.p["D"]; ratio = y / D
        r["ratio"] = ratio
        r["Qfull"] = law.Q(g, D * (1 - 1e-9), S0, p) if S0 > 0 else law.Q(g, D * (1 - 1e-9), max(Sf, 1e-6), p)
        r["Qmax"] = law.Q(g, 0.938 * D, S0, p) if S0 > 0 else 0.0
        if ratio > 0.95:
            r["alerts"].append(("red", f"⛔ ALERTA ROJA: y/D = {ratio:.3f} > 0.95. Riesgo de sellado y "
                                       "presurización; E, Fr y los tirantes alternos pierden sentido físico. "
                                       "Rediseña (mayor D o menor Q) o calcula como conducto a presión."))
        elif ratio >= 0.70:
            r["alerts"].append(("orange", f"⚠ ALERTA NARANJA: y/D = {ratio:.3f} ≥ 0.70. Zona de "
                                          "aproximación al máximo de capacidad; ventilación insuficiente y "
                                          "sensibilidad alta a perturbaciones. Recomendado y/D ≤ 0.70–0.75."))
        if ratio > 0.938:
            r["alerts"].append(("orange", "⚠ y/D > 0.938: Q vuelve a DECRECER con el tirante; zona "
                                          "inestable (dos tirantes para el mismo Q)."))
        if len(nds) > 1:
            r["alerts"].append(("orange", "⚠ Existen DOS tirantes normales para este Q "
                                          f"({', '.join(f'{v:.4f}' for v in nds)} {U.L}); el mayor es inestable."))
        if S0 > 0 and Q > r["Qmax"] > 0:
            r["alerts"].append(("red", "⛔ Q > Q_max a superficie libre: el conducto trabajará a presión."))
    if 0.9 <= Fr <= 1.1:
        r["alerts"].append(("orange", f"⚠ Fr = {Fr:.3f} ≈ 1: flujo cercano al crítico, superficie "
                                      "inestable (ondas). Evita 0.9 < Fr < 1.1 en el diseño."))
    if r["Re"] < 2000:
        r["alerts"].append(("orange", f"⚠ Re = {r['Re']:.0f} < 2000: régimen laminar/transición. "
                                      "Manning/Chézy no son válidos: usa Darcy–Weisbach."))
    if law.key == "kozeny":
        Rp = r["extra"].get("Re_p", 0)
        if Rp > 10:
            r["alerts"].append(("red", f"⛔ Kozeny–Carman fuera de validez: Re_p = {Rp:.1f} > 10 "
                                       "(flujo no laminar en el poro). Usa Ergun/Forchheimer."))
        r["alerts"].append(("orange", "⚠ Ley de medio poroso aplicada: interpreta el resultado como "
                                      "flujo de Darcy a través del lecho, no como canal libre."))
    if S0 <= 0:
        r["alerts"].append(("orange", "⚠ S0 ≤ 0 (horizontal/adversa): no existe tirante normal; "
                                      "el flujo es necesariamente variado."))
    return r

# ------------------------------- Diseño -----------------------------------
V_PERM = [("Arena suelta", 0.45), ("Limo / arena fina", 0.60), ("Arcilla firme", 1.20),
          ("Césped / vegetación", 1.50), ("Grava / boleo", 1.80), ("Mampostería", 2.50),
          ("Concreto", 4.00), ("Roca sana", 6.00)]

def solve_b(y, Q, S0, law, p, kind="rect", z=0.0):
    def f(b):
        g = SECTIONS[kind](b=b, z=z) if kind == "trap" else SECTIONS[kind](b=b)
        return law.Q(g, y, S0, p) - Q
    return bisect(f, 1e-4, 1e4)

def solve_D(ratio, Q, S0, law, p):
    def f(D): return law.Q(Circ(D=D), ratio * D, S0, p) - Q
    return bisect(f, 1e-4, 1e4)

def best_section(kind, z, Q, S0, law, p):
    if kind in ("rect", "trap"):
        zz = z if kind == "trap" else 0.0
        cb = 2 * (math.sqrt(1 + zz ** 2) - zz)
        def f(y):
            g = SECTIONS[kind](b=cb * y, z=zz) if kind == "trap" else Rect(b=cb * y)
            return law.Q(g, y, S0, p) - Q
        y = bisect(f, 1e-5, 1e3)
        return None if y is None else (y, cb * y)
    if kind == "tri":
        def f(y): return law.Q(Tri(z=1.0), y, S0, p) - Q
        y = bisect(f, 1e-5, 1e3)
        return None if y is None else (y, 1.0)
    if kind == "circ":
        D = solve_D(0.938, Q, S0, law, p)
        return None if D is None else (0.938 * D, D)
    return None

# ============================ TEORÍA (fuente única) =========================
DOC = [
("h1", "1. Marco general, símbolos y validez"),
("p", "Flujo permanente en canal prismático. y: tirante; A: área mojada; P: perímetro mojado; T: ancho superficial; R = A/P: radio hidráulico; D_h = A/T: profundidad hidráulica; S0: pendiente de plantilla; Sf: pendiente de la línea de energía; α: coeficiente de Coriolis (1.0–1.1); Q: caudal; V = Q/A."),
("eq", r"$Q=AV,\qquad R=\frac{A}{P},\qquad D_h=\frac{A}{T},\qquad S_0=\sin\theta,\qquad \cos\theta=\frac{1}{\sqrt{1+S_0^{2}}}$"),
("p", "Ecuación de energía entre dos secciones (carga total referida a un datum):"),
("eq", r"$z_1+y_1\cos\theta+\frac{\alpha_1V_1^{2}}{2g}=z_2+y_2\cos\theta+\frac{\alpha_2V_2^{2}}{2g}+h_f$"),
("p", "En flujo uniforme y = y_n y V = cte, por lo tanto Sf = S0. Todas las fórmulas de resistencia (Chézy, Manning, Kutter, Bazin, Pavlovskii, Agroskin, Strickler) son la MISMA estructura V = C√(RS); lo único que cambia entre autores es cómo se evalúa C."),
("h1", "2. Chézy (1769): deducción por balance de fuerzas"),
("p", "Volumen de control de longitud L en flujo uniforme (aceleración nula). En la dirección del flujo:"),
("eq", r"$W\sin\theta+F_{p1}-F_{p2}-\tau_0PL=0$"),
("p", "Como el tirante es constante las fuerzas de presión se cancelan. Con W = ρ g A L:"),
("eq", r"$\rho gAL\sin\theta=\tau_0PL\ \Rightarrow\ \tau_0=\rho g\frac{A}{P}S_0=\rho gRS_0$"),
("p", "Hipótesis de resistencia cuadrática (turbulencia rugosa): τ0 = k ρ V². Igualando y despejando:"),
("eq", r"$k\rho V^{2}=\rho gRS_0\ \Rightarrow\ V=\sqrt{\frac{g}{k}}\sqrt{RS_0}=C\sqrt{RS_0},\qquad C=\sqrt{\frac{g}{k}}=\sqrt{\frac{8g}{f}}$"),
("eq", r"$Q=AC\sqrt{RS_0}=K\sqrt{S_0},\qquad K=AC\sqrt{R}$"),
("p", "K es el módulo de caudal (conveyance). [C] = L^½/T: por eso C cambia con el sistema de unidades. Chézy no da C: de ahí nacen todos los autores siguientes."),
("h1", "3. Darcy–Weisbach + Colebrook–White (vía racional)"),
("p", "Con D_h = 4R y S = h_f/L, la ecuación de Darcy–Weisbach da:"),
("eq", r"$S=\frac{f}{4R}\frac{V^{2}}{2g}\ \Rightarrow\ V=\sqrt{\frac{8gRS}{f}},\qquad \tau_0=\frac{f}{8}\rho V^{2}$"),
("eq", r"$\frac{1}{\sqrt{f}}=-2\,\mathrm{log}_{10}\left(\frac{k_s}{14.8R}+\frac{2.51}{Re\sqrt{f}}\right),\qquad Re=\frac{4RV}{\nu}$"),
("p", "Es implícita: el programa la resuelve iterativamente. En régimen laminar de canal ancho f = 96/Re. Es la única formulación que cubre laminar, transición y turbulento, y la que conviene usar si Re < 2000 o si se quiere rugosidad física medible k_s."),
("h1", "4. Manning (1889): forma, origen y deducción del exponente 1/6"),
("eq", r"$V=\frac{k_n}{n}R^{2/3}S_0^{1/2},\qquad C=\frac{k_nR^{1/6}}{n},\qquad k_n=1\ \mathrm{(SI)},\ 1.4859\ \mathrm{(ft)}$"),
("p", "Manning la obtuvo empíricamente (Gauckler la había propuesto en 1867). Su justificación teórica viene de la ley logarítmica de pared rugosa (Keulegan, 1938): con u* = √(gRS),"),
("eq", r"$\frac{V}{u_*}=6.25+5.75\,\mathrm{log}_{10}\frac{R}{k_s}\ \Rightarrow\ C=\sqrt{g}\left(6.25+5.75\,\mathrm{log}_{10}\frac{R}{k_s}\right)\approx 18\,\mathrm{log}_{10}\frac{12.2R}{k_s}$"),
("p", "Ajustando esa ley logarítmica por una potencia en el rango usual 10 < R/k_s < 1000 se obtiene C ∝ R^{1/6}, es decir el exponente 2/3 de Manning. El puente con la rugosidad granular es Strickler:"),
("eq", r"$n\approx\frac{d_{50}^{1/6}}{21.1}\ (d_{50}\ \mathrm{en\ m}),\qquad k_{st}=\frac{1}{n}$"),
("p", "Análisis dimensional: [n] = T/L^⅓, de donde k_n = (3.28084)^⅓ = 1.4859 al pasar a pies. Manning es dimensionalmente NO homogénea: nunca uses n de SI con R en pies sin el factor 1.486. Válida en turbulencia rugosa; en secciones compuestas hay que subdividir y sumar módulos K, no promediar n."),
("h1", "5. Ganguillet–Kutter (1869)"),
("eq", r"$C=\frac{23+\frac{0.00155}{S}+\frac{1}{N}}{1+\left(23+\frac{0.00155}{S}\right)\frac{N}{\sqrt{R}}}\quad\mathrm{(SI)}$"),
("eq", r"$C=\frac{41.65+\frac{0.00281}{S}+\frac{1.811}{N}}{1+\left(41.65+\frac{0.00281}{S}\right)\frac{N}{\sqrt{R}}}\quad\mathrm{(ft)}$"),
("p", "Ajuste a datos del Rin y del Mississippi. N se parece a n pero no es idéntico. La dependencia de C con S no tiene base física (en turbulencia rugosa C no depende de S): es su principal crítica y la razón de su desuso actual. Aquí se resuelve S_f numéricamente porque C depende de S."),
("h1", "6. Bazin (1897)"),
("eq", r"$C=\frac{87}{1+\frac{m}{\sqrt{R}}}\ \mathrm{(SI)},\qquad C=\frac{157.6}{1+\frac{m}{\sqrt{R}}}\ \mathrm{(ft)}$"),
("p", "Seis clases de rugosidad m (0.06 a 1.75). Nota de consistencia: 87/√0.3048 = 157.6. No depende de S; buena para canales revestidos y de laboratorio."),
("h1", "7. Pavlovskii (1925) y Agroskin"),
("eq", r"$C=\frac{1}{n}R^{y},\qquad y=2.5\sqrt{n}-0.13-0.75\sqrt{R}\left(\sqrt{n}-0.10\right)$"),
("p", "Pavlovskii generaliza Manning (y = 1/6 es un caso particular). Simplificaciones: y ≈ 1.5√n si R < 1 m; y ≈ 1.3√n si R > 1 m. Agroskin propone la forma logarítmica:"),
("eq", r"$C=\frac{1}{n}+17.72\,\mathrm{log}_{10}R\quad(R\ \mathrm{en\ m})$"),
("h1", "8. Kozeny–Carman (1927/1937): medio poroso, no superficie libre"),
("p", "Deducción: se modela el poro como un haz de capilares; Hagen–Poiseuille da v_poro ∝ (R_h,poro²/μ)·gradiente, con R_h,poro = ε/[S0(1−ε)] (volumen de poro / superficie mojada). Multiplicando por ε para pasar a velocidad específica de Darcy:"),
("eq", r"$v_D=\frac{\rho g}{\mu}\frac{\varepsilon^{3}}{k_0S_0^{2}(1-\varepsilon)^{2}}\,i=\frac{g}{\nu}k\,i,\qquad k=\frac{\varepsilon^{3}}{k_0S_0^{2}(1-\varepsilon)^{2}}$"),
("eq", r"$S_0=\frac{6}{d}\ \mathrm{(esferas)},\ k_0=5\ \Rightarrow\ k=\frac{d^{2}\varepsilon^{3}}{180(1-\varepsilon)^{2}}$"),
("p", "Validez: Re_p = v_D·d/ν ≲ 1–10 (laminar). Aplicación legítima en canales: escollera, gaviones, drenes y filtros. NO describe flujo a superficie libre; si tu bibliografía cita una fórmula de resistencia llamada 'Kozeny' con otra forma, introdúcela en la ley potencial V = K R^a S^b. Para escollera con Re_p grande usa Ergun/Forchheimer."),
("h1", "9. Energía específica: deducción"),
("p", "Referida al fondo del canal (datum local), con V = Q/A:"),
("eq", r"$E=y\cos\theta+\frac{\alpha V^{2}}{2g}=y\cos\theta+\frac{\alpha Q^{2}}{2gA(y)^{2}}$"),
("p", "Para Q fijo, E(y) tiene dos ramas (y→0 ⇒ E→∞; y→∞ ⇒ E→y) y un mínimo. Derivando, con dA/dy = T:"),
("eq", r"$\frac{dE}{dy}=\cos\theta-\frac{\alpha Q^{2}}{gA^{3}}\frac{dA}{dy}=\cos\theta-\frac{\alpha Q^{2}T}{gA^{3}}=0$"),
("h1", "10. Flujo crítico, número de Froude y factor de sección"),
("eq", r"$\frac{\alpha Q^{2}T}{gA^{3}}=\cos\theta\ \Longleftrightarrow\ Fr=1,\qquad Fr=\sqrt{\frac{\alpha Q^{2}T}{gA^{3}\cos\theta}}=\frac{V}{\sqrt{gD_h\cos\theta/\alpha}}$"),
("eq", r"$Z=A\sqrt{\frac{A}{T}}\ ;\qquad Z_c=\frac{Q}{\sqrt{g}}\ \mathrm{(con}\ \alpha=\cos\theta=1)$"),
("p", "Soluciones analíticas de y_c (α = 1, θ pequeño): rectangular con q = Q/b; triangular con talud z; parabólica y = k x²:"),
("eq", r"$y_c=\left(\frac{q^{2}}{g}\right)^{1/3},\qquad y_c=\left(\frac{2Q^{2}}{gz^{2}}\right)^{1/5},\qquad y_c=\left(\frac{27kQ^{2}}{32g}\right)^{1/4}$"),
("eq", r"$E_{min}=1.5\,y_c\ \mathrm{(rect)},\quad 1.25\,y_c\ \mathrm{(tri)},\quad \frac{4}{3}y_c\ \mathrm{(parab)}$"),
("p", "En sección circular y_c es implícita: el programa la obtiene por búsqueda de raíz. Fr < 1: subcrítico, el control está aguas abajo (las perturbaciones suben); Fr > 1: supercrítico, el control está aguas arriba. Cerca de Fr = 1 la superficie es inestable: evita 0.9 < Fr < 1.1."),
("h1", "11. Tirantes alternos (≠ conjugados)"),
("p", "Dos tirantes son ALTERNOS si tienen la misma energía específica E para el mismo Q: uno subcrítico y otro supercrítico."),
("eq", r"$y_1+\frac{\alpha Q^{2}}{2gA_1^{2}}=y_2+\frac{\alpha Q^{2}}{2gA_2^{2}}=E$"),
("p", "En sección rectangular la ecuación es cúbica y se resuelve analíticamente:"),
("eq", r"$y^{3}-Ey^{2}+\frac{q^{2}}{2g}=0$"),
("p", "Si E < E_min no hay solución física; en tubería, si E supera E(D) el 'alterno' exigiría conducto a presión y el programa lo indica."),
("h1", "12. Cantidad de movimiento: tirantes conjugados y salto hidráulico"),
("eq", r"$M=A\bar{y}+\frac{Q^{2}}{gA}\ ;\qquad M_1=M_2\ \mathrm{(resalto)}$"),
("eq", r"$y_2=\frac{y_1}{2}\left(\sqrt{1+8Fr_1^{2}}-1\right),\qquad \Delta E=\frac{(y_2-y_1)^{3}}{4y_1y_2}\quad\mathrm{(rect)}$"),
("p", "Clasificación USBR por Fr1: 1–1.7 ondulado; 1.7–2.5 débil; 2.5–4.5 oscilante; 4.5–9 estable (el mejor para disipación); >9 fuerte. Alternos conservan E; conjugados conservan M y disipan energía: no confundir."),
("h1", "13. Clasificación de pendientes y perfiles de flujo variado"),
("eq", r"$S_c=\left(\frac{Q}{K(y_c)}\right)^{2}$"),
("p", "M (suave) si y_n > y_c; S (fuerte) si y_n < y_c; C (crítica) si y_n ≈ y_c; H si S0 = 0; A si S0 < 0. Zonas: 1 por encima de ambos tirantes, 2 entre ellos, 3 por debajo. De ahí los 12 perfiles M1, M2, M3, S1, S2, S3, C1, C3, H2, H3, A2, A3."),
("h1", "14. Ecuación del flujo gradualmente variado (deducción)"),
("p", "Derivando la carga total H = z + y cosθ + αV²/2g respecto de x, con dH/dx = −Sf y dz/dx = −S0:"),
("eq", r"$-S_f=-S_0+\cos\theta\frac{dy}{dx}+\frac{d}{dx}\left(\frac{\alpha Q^{2}}{2gA^{2}}\right)$"),
("eq", r"$\frac{dy}{dx}\left(\cos\theta-\frac{\alpha Q^{2}T}{gA^{3}}\right)=S_0-S_f\ \Rightarrow\ \frac{dy}{dx}=\frac{S_0-S_f}{1-Fr^{2}}$"),
("p", "El programa integra esta EDO con Runge–Kutta 4 y paso adaptativo, marchando aguas arriba si Fr < 1 y aguas abajo si Fr > 1 (dirección del control). Se detiene al aproximarse a y_n, al acercarse al crítico (salto), al secarse la sección o al llenarse la tubería. Alternativas clásicas: método del tramo directo Δx = ΔE/(S0 − S̄f) y método del tramo estándar (iterativo en secciones fijas)."),
("h1", "15. Sección circular cerrada a superficie libre"),
("eq", r"$\theta=2\,\mathrm{arccos}\left(1-\frac{2y}{D}\right),\quad A=\frac{D^{2}}{8}(\theta-\sin\theta),\quad P=\frac{D\theta}{2},\quad T=D\sin\frac{\theta}{2}$"),
("p", "Consecuencias: Q_max ocurre en y/D ≈ 0.938 (no lleno) y V_max en y/D ≈ 0.81, porque a partir de ahí P crece más rápido que A. Para Q < Q_max existen DOS tirantes normales: el superior es inestable (oleaje, sellado, golpe de ariete si se presuriza)."),
("p", "Criterios implementados: y/D ≥ 0.70 → ALERTA NARANJA (zona de aproximación al máximo, ventilación limitada); y/D > 0.95 → ALERTA ROJA (riesgo de presurización: el modelo de superficie libre deja de ser válido). En alcantarillado se suele limitar y/D a 0.70–0.80 según norma."),
("h1", "16. Sección hidráulicamente óptima"),
("p", "Para Q, S0 y rugosidad dados, minimizar P (y por tanto revestimiento/excavación) equivale a maximizar R. Resultado: R = y/2 en rectangular y trapezoidal."),
("eq", r"$b=2y\ \mathrm{(rect)},\qquad b=2y\left(\sqrt{1+z^{2}}-z\right)\ \mathrm{(trap)},\qquad z_{opt}=\frac{1}{\sqrt{3}}\ (60^\circ)$"),
("p", "Triangular óptima: z = 1 (45°). Circular: máximo caudal en y/D = 0.938, pero por estabilidad se diseña a 0.70–0.80. Verifica siempre velocidades mínimas (autolimpieza ≈ 0.6 m/s) y máximas permisibles según material, y añade bordo libre."),
("h1", "17. Referencias"),
("p", "Chow, V.T. (1959) Open-Channel Hydraulics. Henderson, F.M. (1966) Open Channel Flow. Chaudhry, M.H. (2008) Open-Channel Flow, 2ª ed. Sturm, T.W. (2010) Open Channel Hydraulics. Sotelo Ávila, G. Hidráulica general. Keulegan (1938); Colebrook (1939); Strickler (1923); Kozeny (1927); Carman (1937)."),
]

def latex_png(eq, fontsize=13, dpi=130):
    fig = Figure(figsize=(8, 1.2), dpi=dpi)
    FigureCanvasAgg(fig)
    fig.text(0.01, 0.5, eq, fontsize=fontsize, color="#101010")
    buf = io.BytesIO()
    fig.savefig(buf, format="png", dpi=dpi, bbox_inches="tight", pad_inches=0.07, facecolor="white")
    fig.clear()
    return base64.b64encode(buf.getvalue()).decode()

def fig_b64(fig):
    buf = io.BytesIO(); fig.savefig(buf, format="png", dpi=110, bbox_inches="tight"); buf.seek(0)
    return base64.b64encode(buf.read()).decode()

# ================================ GUI =======================================
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("HidroCanal Pro 1.0 — cálculo, diseño y simulación de canales")
        self.geometry("1440x920"); self.minsize(1180, 720)
        self.images = []; self.res = None; self.gvf_data = None; self.theory_built = False
        st = ttk.Style(self)
        try: st.theme_use("clam")
        except Exception: pass
        st.configure("TNotebook.Tab", padding=(12, 6))
        st.configure("Treeview", rowheight=21)
        self._toolbar()
        self.nb = ttk.Notebook(self); self.nb.pack(fill="both", expand=True, padx=6, pady=6)
        self.t_calc = ttk.Frame(self.nb); self.t_plot = ttk.Frame(self.nb)
        self.t_gvf = ttk.Frame(self.nb); self.t_des = ttk.Frame(self.nb)
        self.t_tab = ttk.Frame(self.nb); self.t_the = ttk.Frame(self.nb)
        for f, t in ((self.t_calc, "1 · Cálculo"), (self.t_plot, "2 · Gráficas"),
                     (self.t_gvf, "3 · Simulación GVF"), (self.t_des, "4 · Diseño"),
                     (self.t_tab, "5 · Tablas de autores"), (self.t_the, "6 · Teoría y deducciones")):
            self.nb.add(f, text=t)
        self._build_calc(); self._build_plot(); self._build_gvf(); self._build_design()
        self._build_tables()
        self.nb.bind("<<NotebookTabChanged>>", self._on_tab)
        self.bind("<F5>", lambda e: self.compute())
        self.after(300, self.compute)

    # ------------------------------ toolbar -------------------------------
    def _toolbar(self):
        bar = ttk.Frame(self); bar.pack(fill="x", padx=6, pady=(6, 0))
        ttk.Button(bar, text="▶ Calcular (F5)", command=self.compute).pack(side="left")
        ttk.Label(bar, text="   Unidades:").pack(side="left")
        self.v_units = tk.StringVar(value="SI")
        cb = ttk.Combobox(bar, textvariable=self.v_units, values=["SI", "Inglés"], width=8, state="readonly")
        cb.pack(side="left"); cb.bind("<<ComboboxSelected>>", self._units)
        ttk.Button(bar, text="💾 Reporte HTML", command=self.report).pack(side="left", padx=6)
        ttk.Button(bar, text="💾 Curvas CSV", command=self.csv_curves).pack(side="left")
        ttk.Button(bar, text="💾 Perfil CSV", command=self.csv_profile).pack(side="left")
        ttk.Label(bar, text="HidroCanal Pro · flujo permanente a superficie libre",
                  foreground="#555").pack(side="right")

    def _units(self, *_):
        U.system = "SI" if self.v_units.get() == "SI" else "EN"
        self._geom_changed(); self.compute()

    # ------------------------------- cálculo ------------------------------
    def _build_calc(self):
        left = ttk.Frame(self.t_calc); left.pack(side="left", fill="y", padx=6, pady=6)
        right = ttk.Frame(self.t_calc); right.pack(side="left", fill="both", expand=True, padx=6, pady=6)

        gs = ttk.LabelFrame(left, text="Sección transversal"); gs.pack(fill="x", pady=3)
        self.v_sec = tk.StringVar(value="Rectangular")
        cb = ttk.Combobox(gs, textvariable=self.v_sec, values=[c.label for c in SECTIONS.values()],
                          state="readonly", width=28)
        cb.pack(fill="x", padx=4, pady=4); cb.bind("<<ComboboxSelected>>", self._geom_changed)
        self.gframe = ttk.Frame(gs); self.gframe.pack(fill="x", padx=4, pady=2)

        hs = ttk.LabelFrame(left, text="Datos hidráulicos"); hs.pack(fill="x", pady=3)
        self.v_mode = tk.StringVar(value="Qy")
        for txt, val in (("Dado Q → tirante normal (uniforme)", "Qy"),
                         ("Dado y → caudal (uniforme)", "yQ"),
                         ("Dados Q y y → Sf, E, Fr (no uniforme)", "QQ")):
            ttk.Radiobutton(hs, text=txt, variable=self.v_mode, value=val).pack(anchor="w", padx=4)
        self.v = {}
        for k, lab, dv in (("S0", "S0 (m/m)", "0.001"), ("Q", "Q", "3.0"),
                           ("y", "y (tirante)", "1.0"), ("alpha", "α (Coriolis)", "1.0")):
            row = ttk.Frame(hs); row.pack(fill="x", padx=4, pady=1)
            ttk.Label(row, text=lab, width=14).pack(side="left")
            self.v[k] = tk.StringVar(value=dv)
            ttk.Entry(row, textvariable=self.v[k], width=12).pack(side="left")

        ls = ttk.LabelFrame(left, text="Ley de resistencia (autor)"); ls.pack(fill="x", pady=3)
        self.v_law = tk.StringVar(value="manning")
        cbl = ttk.Combobox(ls, textvariable=self.v_law, values=LAW_ORDER, state="readonly", width=16)
        cbl.pack(fill="x", padx=4, pady=3); cbl.bind("<<ComboboxSelected>>", self._law_changed)
        self.lbl_auth = ttk.Label(ls, text="", foreground="#334", wraplength=290)
        self.lbl_auth.pack(fill="x", padx=4)
        self.lbl_eq = ttk.Label(ls); self.lbl_eq.pack(fill="x", padx=4, pady=2)
        self.lframe = ttk.Frame(ls); self.lframe.pack(fill="x", padx=4, pady=2)

        cs = ttk.LabelFrame(left, text="Constantes del autor (doble clic → cargar)")
        cs.pack(fill="both", expand=True, pady=3)
        self.tv_c = ttk.Treeview(cs, height=9, show="headings")
        sc = ttk.Scrollbar(cs, orient="vertical", command=self.tv_c.yview)
        self.tv_c.configure(yscrollcommand=sc.set)
        self.tv_c.pack(side="left", fill="both", expand=True, padx=(4, 0), pady=4)
        sc.pack(side="left", fill="y", pady=4)
        self.tv_c.bind("<Double-1>", self._pick)

        self.banner = tk.Label(right, text="—", bg="#2e7d32", fg="white", anchor="w",
                               font=("Segoe UI", 11, "bold"), justify="left", wraplength=880, pady=6)
        self.banner.pack(fill="x")
        fr = ttk.Frame(right); fr.pack(fill="both", expand=True)
        self.txt = tk.Text(fr, wrap="none", font=("Consolas", 10), bg="#fbfbfd")
        sy = ttk.Scrollbar(fr, orient="vertical", command=self.txt.yview)
        sx = ttk.Scrollbar(right, orient="horizontal", command=self.txt.xview)
        self.txt.configure(yscrollcommand=sy.set, xscrollcommand=sx.set)
        self.txt.pack(side="left", fill="both", expand=True); sy.pack(side="left", fill="y")
        sx.pack(fill="x")
        for tag, col, bold in (("h", "#0b3d91", True), ("ok", "#1b5e20", False),
                               ("or", "#b35c00", False), ("rd", "#b71c1c", True), ("dim", "#666", False)):
            self.txt.tag_configure(tag, foreground=col, font=("Consolas", 10, "bold" if bold else "normal"))
        self._geom_changed(); self._law_changed()

    def _geom_changed(self, *_):
        for w in self.gframe.winfo_children(): w.destroy()
        lab2kind = {c.label: c.kind for c in SECTIONS.values()}
        cls = SECTIONS[lab2kind[self.v_sec.get()]]
        self.gvars = {}
        for k, lab, dv in cls.fields:
            row = ttk.Frame(self.gframe); row.pack(fill="x", pady=1)
            ttk.Label(row, text=f"{lab} [{U.L}]", width=20).pack(side="left")
            self.gvars[k] = tk.StringVar(value=f"{dv:g}")
            ttk.Entry(row, textvariable=self.gvars[k], width=10).pack(side="left")
        self.gkind = cls.kind

    def _law_changed(self, *_):
        for w in self.lframe.winfo_children(): w.destroy()
        law = LAWS[self.v_law.get()]
        self.lbl_auth.configure(text=f"{law.author} ({law.year})")
        self.lvars = {}
        for k, lab, dv in law.params:
            row = ttk.Frame(self.lframe); row.pack(fill="x", pady=1)
            ttk.Label(row, text=lab, width=16).pack(side="left")
            self.lvars[k] = tk.StringVar(value=f"{dv:g}")
            ttk.Entry(row, textvariable=self.lvars[k], width=12).pack(side="left")
        try:
            img = tk.PhotoImage(data=latex_png(law.formula, fontsize=11, dpi=110))
            self.images.append(img); self.lbl_eq.configure(image=img)
        except Exception:
            self.lbl_eq.configure(text=law.formula)
        self.tv_c["columns"] = law.cols
        for c in law.cols:
            self.tv_c.heading(c, text=c)
            self.tv_c.column(c, width=150 if law.cols.index(c) == 0 else 80,
                             anchor="w" if law.cols.index(c) == 0 else "e")
        self.tv_c.delete(*self.tv_c.get_children())
        for row in law.rows: self.tv_c.insert("", "end", values=row)

    def _pick(self, _):
        law = LAWS[self.v_law.get()]; sel = self.tv_c.selection()
        if not sel: return
        vals = self.tv_c.item(sel[0], "values")
        try:
            if law.key == "custom":
                for key, i in (("K", 1), ("a", 2), ("b", 3)):
                    self.lvars[key].set(f"{float(vals[i]):g}")
            else:
                key = law.params[0][0]
                self.lvars[key].set(f"{float(str(vals[min(law.pick, len(vals)-1)])):g}")
        except Exception: pass

    def _read(self):
        g = SECTIONS[self.gkind](**{k: float(v.get()) for k, v in self.gvars.items()})
        law = LAWS[self.v_law.get()]
        p = {k: float(v.get()) for k, v in self.lvars.items()}
        S0 = float(self.v["S0"].get()); alpha = float(self.v["alpha"].get())
        Q = float(self.v["Q"].get()); y = float(self.v["y"].get())
        return g, law, p, S0, alpha, Q, y

    # ------------------------------ compute -------------------------------
    def compute(self):
        try:
            g, law, p, S0, alpha, Q, y = self._read()
        except Exception as e:
            messagebox.showerror("Datos inválidos", f"Revisa los valores numéricos.\n{e}"); return
        mode = self.v_mode.get()
        r = analyze(g, law, p, mode, Q, y, S0, alpha)
        self.res = r
        self._show(r); self._plots(r)
        if "error" not in r:
            self.v["y"].set(f"{r['y']:.6g}"); self.v["Q"].set(f"{r['Q']:.6g}")
            self.gv_y0.set(f"{r['y']:.6g}")

    def _show(self, r):
        t = self.txt; t.delete("1.0", "end")
        worst = "green"
        for lvl, _ in r.get("alerts", []):
            if lvl == "red": worst = "red"
            elif lvl == "orange" and worst != "red": worst = "orange"
        cols = {"green": ("#2e7d32", "✔ Sin advertencias críticas"),
                "orange": ("#ef6c00", "⚠ PRECAUCIÓN — revisar advertencias"),
                "red": ("#c62828", "⛔ ALERTA MÁXIMA — condición no admisible")}
        if r.get("alerts"):
            self.banner.configure(bg=cols[worst][0],
                                  text="   |   ".join(m for _, m in r["alerts"])[:600])
        else:
            self.banner.configure(bg=cols["green"][0], text="   " + cols["green"][1])
        if "error" in r:
            t.insert("end", r["error"] + "\n", "rd"); return
        g, law = r["g"], r["law"]; L, QU, VU = U.L, U.Q, U.V
        def h(s): t.insert("end", "\n" + s + "\n", "h")
        def ln(s, tag=""): t.insert("end", s + "\n", tag)
        h(f"═══ SECCIÓN {g.label} — {g.desc()} [{L}] ═══")
        ln(f"y = {r['y']:.5f} {L}    A = {r['A']:.5f} m²({L}²)   P = {r['P']:.5f} {L}   "
           f"R = {r['R']:.5f} {L}   T = {r['T']:.5f} {L}   D_h = {r['Dh']:.5f} {L}")
        ln(f"A/P = R   |   Factor de sección Z = A√(A/T) = {r['Z']:.5f}   |   "
           f"Módulo de caudal K = Q/√Sf = {r['K']:.4f}")
        h(f"═══ LEY: {law.author} ({law.year}) ═══")
        ln("Parámetros: " + ", ".join(f"{k} = {v:g}" for k, v in r["p"].items()))
        ln(f"S0 = {r['S0']:g}   Sf = {r['Sf']:.6g}   α = {r['alpha']:g}   cosθ = {r['cos']:.6f}")
        ln(f"V = {r['V']:.5f} {VU}   Q = {r['Q']:.6f} {QU}   τ0 = ρgRSf = {r['tau0']:.3f} Pa")
        ln(f"Re = 4RV/ν = {r['Re']:.3g}  →  " +
           ("laminar" if r["Re"] < 2000 else "transición" if r["Re"] < 1e4 else "turbulento"))
        if r.get("extra"):
            ln("Específicos de la ley: " + ", ".join(f"{k} = {v:.5g}" for k, v in r["extra"].items()), "dim")
        h("═══ RÉGIMEN, ENERGÍA Y TIRANTES ═══")
        ln(f"Fr = {r['Fr']:.5f}   →   RÉGIMEN {r['regime'].upper()}",
           "ok" if r["Fr"] < 0.99 else ("or" if r["Fr"] <= 1.01 else "rd"))
        ln(f"Energía específica E = y·cosθ + αV²/2g = {r['E']:.5f} {L}")
        if r.get("yc"):
            ln(f"Tirante crítico  y_c = {r['yc']:.5f} {L}   E_min = {r['Emin']:.5f} {L}   "
               f"Pendiente crítica S_c = {r['Sc']:.6g}")
        if r.get("yn_list"):
            ln("Tirante(s) normal(es) y_n = " + ", ".join(f"{v:.5f}" for v in r["yn_list"]) + f" {L}")
        else:
            ln("No existe tirante normal (S0 ≤ 0).", "or")
        for name, v in r.get("alt", []):
            if abs(v - r["y"]) > 1e-6:
                ln(f"Tirante ALTERNO {name}: y = {v:.5f} {L}  (misma E)")
        if r.get("alt") is not None and len(r["alt"]) < 2:
            ln("Nota: no hay par de alternos completo dentro de la sección a superficie libre.", "or")
        for name, v in r.get("conj", []):
            if abs(v - r["y"]) > 1e-6:
                ln(f"Tirante CONJUGADO {name} (resalto): y = {v:.5f} {L}  (misma M)")
        if r.get("M"): ln(f"Función de cantidad de movimiento M = A·ȳ + Q²/(gA) = {r['M']:.5f}")
        if r.get("profile"):
            ln(f"Pendiente tipo {r['slope']} — zona {r['zone']} — PERFIL {r['profile']}: {r['profile_desc']}")
        if "ratio" in r:
            h("═══ TUBERÍA A SUPERFICIE LIBRE ═══")
            rr = r["ratio"]
            tag = "rd" if rr > 0.95 else ("or" if rr >= 0.70 else "ok")
            ln(f"Llenado y/D = {rr:.4f}  ({100*rr:.1f} %)   [naranja ≥ 0.70 ; roja > 0.95]", tag)
            ln(f"Q_lleno ≈ {r['Qfull']:.5f} {QU}   Q_max (y/D=0.938) ≈ {r['Qmax']:.5f} {QU}   "
               f"Q/Q_lleno = {r['Q']/max(r['Qfull'],1e-12):.3f}")
            ln("V_max ocurre en y/D ≈ 0.81; Q_max en y/D ≈ 0.938 (no lleno).", "dim")
        h("═══ COMPARATIVA ENTRE AUTORES (misma geometría, y, S0; coef. normal de tabla) ═══")
        ln(f"{'Autor':<34}{'coef':>12}{'C eq.':>12}{'V':>12}{'Q':>14}")
        for k in LAW_ORDER:
            lw = LAWS[k]
            if k == "kozeny": continue
            pp = {kk: dv for kk, _, dv in lw.params}
            try:
                qq = lw.Q(g, r["y"], r["S0"] if r["S0"] > 0 else r["Sf"], pp)
                cc = qq / (r["A"] * math.sqrt(r["R"] * (r["S0"] if r["S0"] > 0 else r["Sf"])))
                s = ", ".join(f"{kk}={vv:g}" for kk, vv in pp.items())
                ln(f"{lw.author[:33]:<34}{s[:12]:>12}{cc:>12.3f}{qq/r['A']:>12.4f}{qq:>14.5f}", "dim")
            except Exception: pass
        h("═══ ADVERTENCIAS ═══")
        if not r["alerts"]: ln("Ninguna.", "ok")
        for lvl, m in r["alerts"]: ln(m, "rd" if lvl == "red" else "or")

    # ------------------------------- gráficas -----------------------------
    def _build_plot(self):
        top = ttk.Frame(self.t_plot); top.pack(fill="x")
        ttk.Button(top, text="Actualizar", command=lambda: self._plots(self.res)).pack(side="left", padx=4)
        ttk.Button(top, text="Guardar PNG", command=self.save_png).pack(side="left")
        self.fig = Figure(figsize=(11, 7.2), dpi=100, constrained_layout=True)
        self.cv = FigureCanvasTkAgg(self.fig, master=self.t_plot)
        self.cv.get_tk_widget().pack(fill="both", expand=True)
        NavigationToolbar2Tk(self.cv, self.t_plot).update()

    def _plots(self, r):
        if not r or "error" in r: return
        g, Q, alpha, cos = r["g"], r["Q"], r["alpha"], r["cos"]
        closed = isinstance(g, Circ)
        ytop = g.p["D"] if closed else 1.7 * max(r["y"], r.get("yc") or 0, r.get("yn") or 0)
        ys = np.linspace(max(ytop * 0.004, 1e-5), ytop * (0.999 if closed else 1.0), 500)
        Es = np.array([energy(g, y, Q, alpha, cos) for y in ys])
        Qs = np.array([r["law"].Q(g, y, max(r["S0"], r["Sf"], 1e-9), r["p"]) for y in ys])
        Fs = np.array([math.sqrt(froude2(g, y, Q, alpha, cos)) for y in ys])
        self.curve = (ys, Es, Qs, Fs)
        self.fig.clear()
        a1, a2, a3, a4 = [self.fig.add_subplot(2, 2, i) for i in (1, 2, 3, 4)]
        # E(y)
        a1.plot(Es, ys, "b-", lw=2, label="E(y)")
        a1.plot([r["E"], r["E"]], [0, ytop], "k--", lw=1, label=f"E = {r['E']:.3f}")
        if r.get("yc"):
            a1.plot(r["Emin"], r["yc"], "ro", ms=7, label=f"crítico y_c={r['yc']:.3f}")
        a1.plot(r["E"], r["y"], "gs", ms=8, label=f"actual y={r['y']:.3f}")
        for _, v in r.get("alt", []):
            if abs(v - r["y"]) > 1e-6: a1.plot(r["E"], v, "m^", ms=8)
        a1.set_xlim(0, min(np.nanmax(Es), max(3 * r["E"], 2.2 * r.get("Emin", r["E"]))))
        a1.set_ylim(0, ytop); a1.grid(alpha=.3)
        a1.set_xlabel(f"Energía específica E [{U.L}]"); a1.set_ylabel(f"y [{U.L}]")
        a1.set_title("Energía específica y tirantes alternos ▲"); a1.legend(fontsize=7)
        # Q(y)
        a2.plot(Qs, ys, "g-", lw=2)
        a2.plot(r["Q"], r["y"], "ks", ms=7)
        if r.get("yc"): a2.axhline(r["yc"], color="r", ls=":", label="y_c")
        if r.get("yn"): a2.axhline(r["yn"], color="b", ls="--", label="y_n")
        if closed:
            a2.axhline(0.70 * g.p["D"], color="orange", ls="--", label="0.70 D")
            a2.axhline(0.95 * g.p["D"], color="red", ls="--", label="0.95 D")
        a2.set_xlabel(f"Q [{U.Q}]"); a2.set_ylabel(f"y [{U.L}]"); a2.grid(alpha=.3)
        a2.set_title("Curva de capacidad Q(y)"); a2.legend(fontsize=7)
        # Fr(y)
        a3.plot(ys, Fs, "m-", lw=2)
        a3.axhline(1.0, color="k", ls="--")
        a3.axhspan(0, 1, color="green", alpha=.07); a3.axhspan(1, 3, color="red", alpha=.07)
        a3.plot(r["y"], r["Fr"], "ks", ms=7)
        a3.set_ylim(0, min(3.0, max(1.6, 1.4 * r["Fr"]))); a3.set_xlim(0, ytop)
        a3.set_xlabel(f"y [{U.L}]"); a3.set_ylabel("Fr"); a3.grid(alpha=.3)
        a3.text(0.02, 0.55, "SUBcrítico", transform=a3.get_yaxis_transform(), fontsize=8, color="green")
        a3.text(0.02, 1.15, "SUPERcrítico", transform=a3.get_yaxis_transform(), fontsize=8, color="red")
        a3.set_title(f"Froude y régimen — actual Fr={r['Fr']:.3f}")
        # sección
        self._draw_section(a4, r)
        self.cv.draw()

    def _draw_section(self, ax, r):
        g, y = r["g"], r["y"]
        col = "#4fa3d1"
        if "ratio" in r:
            col = "#d32f2f" if r["ratio"] > 0.95 else ("#ef6c00" if r["ratio"] >= 0.70 else "#4fa3d1")
        top = 1.35 * max(y, r.get("yc") or 0, r.get("yn") or 0)
        if isinstance(g, Circ):
            D = g.p["D"]; rad = D / 2
            th = np.linspace(0, 2 * np.pi, 240)
            ax.plot(rad * np.sin(th), rad - rad * np.cos(th), "k-", lw=2)
            t = g.theta(y); ph = np.linspace(-t / 2, t / 2, 160)
            px, py = rad * np.sin(ph), rad - rad * np.cos(ph)
            ax.fill(np.append(px, px[0]), np.append(py, py[0]), color=col, alpha=.65)
            for frac, c, lab in ((0.70, "orange", "0.70 D"), (0.95, "red", "0.95 D")):
                ax.axhline(frac * D, color=c, ls="--", lw=1.2)
                ax.text(D * 0.55, frac * D, lab, fontsize=7, color=c)
            ax.set_xlim(-0.7 * D, 1.1 * D); ax.set_ylim(-0.05 * D, 1.1 * D)
        elif isinstance(g, Parab):
            k = g.p["k"]; xm = math.sqrt(top / k); x = np.linspace(-xm, xm, 200)
            ax.plot(x, k * x * x, "k-", lw=2)
            xw = math.sqrt(y / k); xw_ = np.linspace(-xw, xw, 160)
            ax.fill_between(xw_, k * xw_ * xw_, y, color=col, alpha=.65)
            ax.set_xlim(-1.2 * xm, 1.2 * xm); ax.set_ylim(0, top)
        else:
            b = g.p.get("b", 0.0); z = g.p.get("z", 0.0)
            if isinstance(g, Tri): b = 0.0
            ax.plot([-z * top, 0, b, b + z * top], [top, 0, 0, top], "k-", lw=2)
            ax.fill([-z * y, 0, b, b + z * y], [y, 0, 0, y], color=col, alpha=.65)
            ax.set_xlim(-z * top - 0.2 * max(b, 1), b + z * top + 0.2 * max(b, 1)); ax.set_ylim(0, top)
        if r.get("yc"): ax.axhline(r["yc"], color="r", ls=":", lw=1.2)
        if r.get("yn"): ax.axhline(r["yn"], color="b", ls="--", lw=1.0)
        ax.set_aspect("equal", adjustable="box"); ax.grid(alpha=.25)
        ax.set_title(f"Sección (y={y:.3f} {U.L}) — rojo: y_c, azul: y_n")
        ax.set_xlabel(f"[{U.L}]"); ax.set_ylabel(f"y [{U.L}]")

    def save_png(self):
        f = filedialog.asksaveasfilename(defaultextension=".png", filetypes=[("PNG", "*.png")])
        if f: self.fig.savefig(f, dpi=160, bbox_inches="tight"); messagebox.showinfo("OK", "Gráfica guardada.")

    # ---------------------------- simulación GVF --------------------------
    def _build_gvf(self):
        top = ttk.LabelFrame(self.t_gvf, text="Control de la simulación (flujo gradualmente variado)")
        top.pack(fill="x", padx=6, pady=4)
        self.gv_L = tk.StringVar(value="500"); self.gv_y0 = tk.StringVar(value="1.0")
        self.gv_dir = tk.StringVar(value="auto")
        for lab, var, w in (("Longitud L", self.gv_L, 10), ("y0 (control)", self.gv_y0, 10)):
            ttk.Label(top, text=lab).pack(side="left", padx=(8, 2))
            ttk.Entry(top, textvariable=var, width=w).pack(side="left")
        ttk.Label(top, text="  Dirección:").pack(side="left")
        ttk.Combobox(top, textvariable=self.gv_dir, values=["auto", "up", "down"], width=6,
                     state="readonly").pack(side="left")
        ttk.Button(top, text="▶ Simular perfil", command=self.run_gvf).pack(side="left", padx=8)
        self.gv_lbl = ttk.Label(top, text="", foreground="#333"); self.gv_lbl.pack(side="left", padx=6)
        self.fig2 = Figure(figsize=(11, 4.6), dpi=100, constrained_layout=True)
        self.cv2 = FigureCanvasTkAgg(self.fig2, master=self.t_gvf)
        self.cv2.get_tk_widget().pack(fill="both", expand=True, padx=6)
        NavigationToolbar2Tk(self.cv2, self.t_gvf).update()
        fr = ttk.LabelFrame(self.t_gvf, text="Tabla del perfil (muestreo)")
        fr.pack(fill="both", padx=6, pady=4)
        cols = ("x", "y", "A", "V", "Fr", "E", "Sf", "régimen")
        self.tv_p = ttk.Treeview(fr, columns=cols, show="headings", height=8)
        for c in cols: self.tv_p.heading(c, text=c); self.tv_p.column(c, width=110, anchor="e")
        sc = ttk.Scrollbar(fr, orient="vertical", command=self.tv_p.yview)
        self.tv_p.configure(yscrollcommand=sc.set)
        self.tv_p.pack(side="left", fill="both", expand=True); sc.pack(side="left", fill="y")

    def run_gvf(self):
        if not self.res or "error" in self.res:
            messagebox.showwarning("Atención", "Primero calcula un caso válido."); return
        r = self.res
        try: L = float(self.gv_L.get()); y0 = float(self.gv_y0.get())
        except Exception: messagebox.showerror("Error", "L y y0 deben ser numéricos."); return
        xs, ys, flags, yn, Fr0 = gvf(r["g"], r["law"], r["p"], r["Q"], r["S0"], y0,
                                    r["alpha"], r["cos"], L, self.gv_dir.get())
        self.gvf_data = (xs, ys)
        self.fig2.clear(); ax = self.fig2.add_subplot(111)
        z = -r["S0"] * xs
        ax.plot(xs, z, color="#8d6e63", lw=2, label="plantilla z(x)")
        ax.fill_between(xs, z, z + ys, color="#4fa3d1", alpha=.5, label="agua")
        ax.plot(xs, z + ys, "b-", lw=2, label="superficie y(x)")
        if yn: ax.plot(xs, z + yn, "g--", lw=1.2, label=f"y_n={yn:.3f}")
        if r.get("yc"): ax.plot(xs, z + r["yc"], "r:", lw=1.4, label=f"y_c={r['yc']:.3f}")
        ax.set_xlabel(f"x [{U.L}]  (+ aguas abajo)"); ax.set_ylabel(f"cota [{U.L}]")
        ax.set_title(f"Perfil {r.get('profile','?')} — Fr0={Fr0:.3f} — " +
                     ("marcha aguas arriba" if xs[-1] < 0 else "marcha aguas abajo"))
        ax.grid(alpha=.3); ax.legend(fontsize=8)
        self.cv2.draw()
        self.gv_lbl.configure(text=" | ".join(flags)[:150])
        self.tv_p.delete(*self.tv_p.get_children())
        idx = np.unique(np.linspace(0, len(xs) - 1, min(60, len(xs))).astype(int))
        prof = []
        for i in idx:
            y = float(ys[i]); A = r["g"].A(y); V = r["Q"] / A if A > 0 else 0
            Fr = math.sqrt(froude2(r["g"], y, r["Q"], r["alpha"], r["cos"]))
            E = energy(r["g"], y, r["Q"], r["alpha"], r["cos"]); Sf = r["law"].Sf(r["g"], y, r["Q"], r["p"])
            reg = "sub" if Fr < 0.99 else ("crít" if Fr <= 1.01 else "super")
            vals = (f"{xs[i]:.3f}", f"{y:.4f}", f"{A:.4f}", f"{V:.4f}", f"{Fr:.4f}",
                    f"{E:.4f}", f"{Sf:.6f}", reg)
            self.tv_p.insert("", "end", values=vals); prof.append(vals)
        self.prof_rows = prof

    # -------------------------------- diseño ------------------------------
    def _build_design(self):
        top = ttk.LabelFrame(self.t_des, text="Diseño (usa geometría, ley y S0 de la pestaña 1)")
        top.pack(fill="x", padx=6, pady=6)
        self.d_what = tk.StringVar(value="b dado y")
        ttk.Combobox(top, textvariable=self.d_what, width=28, state="readonly",
                     values=["b dado y", "D dado y/D", "S dado b,y,Q", "Sección óptima"]).pack(side="left", padx=4)
        self.d_y = tk.StringVar(value="1.0"); self.d_ratio = tk.StringVar(value="0.70")
        for lab, var in (("y objetivo", self.d_y), ("y/D objetivo", self.d_ratio)):
            ttk.Label(top, text=lab).pack(side="left", padx=(8, 2))
            ttk.Entry(top, textvariable=var, width=8).pack(side="left")
        ttk.Button(top, text="▶ Diseñar", command=self.design).pack(side="left", padx=10)
        self.d_txt = tk.Text(self.t_des, font=("Consolas", 10), bg="#fbfbfd", wrap="word")
        self.d_txt.pack(fill="both", expand=True, padx=6, pady=6)
        self.d_txt.insert("end", "Velocidades máximas permisibles orientativas (m/s):\n" +
                          "  " + ", ".join(f"{m}: {v}" for m, v in V_PERM) +
                          "\nVelocidad mínima de autolimpieza recomendada ≈ 0.6 m/s.\n"
                          "Bordo libre orientativo: F ≈ max(0.15 m, 0.2·y) — verificar norma.\n")

    def design(self):
        try:
            g, law, p, S0, alpha, Q, y = self._read()
            what = self.d_what.get(); out = []
            if what == "b dado y":
                yy = float(self.d_y.get())
                if self.gkind not in ("rect", "trap"):
                    raise ValueError("Esta opción aplica a sección rectangular o trapezoidal.")
                b = solve_b(yy, Q, S0, law, p, self.gkind, g.p.get("z", 0.0))
                if b is None: raise ValueError("No se encontró solución para b.")
                gg = SECTIONS[self.gkind](b=b, z=g.p.get("z", 0.0)) if self.gkind == "trap" else Rect(b=b)
                out.append(f"b requerido = {b:.5f} {U.L}  para y = {yy:.4f} {U.L}, Q = {Q:.4f} {U.Q}")
            elif what == "D dado y/D":
                ratio = float(self.d_ratio.get())
                if not 0 < ratio < 1: raise ValueError("y/D debe estar entre 0 y 1.")
                D = solve_D(ratio, Q, S0, law, p)
                if D is None: raise ValueError("No se encontró D.")
                gg = Circ(D=D); yy = ratio * D
                out.append(f"D requerido = {D:.5f} {U.L} con y/D = {ratio:.2f} (y = {yy:.4f} {U.L})")
                if ratio >= 0.70:
                    out.append("⚠ NARANJA: y/D ≥ 0.70; se recomienda ≤ 0.70–0.75 por estabilidad."
                               if ratio <= 0.95 else "⛔ ROJA: y/D > 0.95, inadmisible a superficie libre.")
            elif what == "S dado b,y,Q":
                yy = float(self.d_y.get()); S = law.Sf(g, yy, Q, p)
                out.append(f"S necesaria = {S:.7f} (Sf) para Q = {Q:.4f} {U.Q} con y = {yy:.4f} {U.L}")
                gg, y = g, yy
                S0 = S
            else:
                res = best_section(self.gkind, g.p.get("z", 1.0), Q, S0, law, p)
                if res is None: raise ValueError("Sección óptima no disponible para esta geometría.")
                a, b = res
                if self.gkind in ("rect", "trap"):
                    z = g.p.get("z", 0.0) if self.gkind == "trap" else 0.0
                    gg = SECTIONS[self.gkind](b=b, z=z) if self.gkind == "trap" else Rect(b=b)
                    yy = a; out.append(f"SECCIÓN ÓPTIMA (R = y/2): y = {a:.5f} {U.L}, b = {b:.5f} {U.L}")
                elif self.gkind == "tri":
                    gg = Tri(z=1.0); yy = a; out.append(f"Triangular óptima z=1 (45°): y = {a:.5f} {U.L}")
                else:
                    gg = Circ(D=b); yy = a
                    out.append(f"Circular de máximo caudal: D = {b:.5f} {U.L}, y = 0.938D = {a:.5f} {U.L}")
                    out.append("⚠ Por estabilidad diseña a y/D ≈ 0.70–0.75, no a 0.938.")
            rr = analyze(gg, law, p, "yQ" if what != "S dado b,y,Q" else "QQ", Q, yy, S0, alpha)
            out.append(f"A = {rr['A']:.5f}  P = {rr['P']:.5f}  R = {rr['R']:.5f}  "
                       f"V = {rr['V']:.4f} {U.V}  Fr = {rr['Fr']:.4f} ({rr['regime']})")
            if U.system == "SI":
                if rr["V"] < 0.6: out.append("⚠ V < 0.6 m/s: riesgo de sedimentación (aumenta S o reduce sección).")
                if rr["V"] > 4.0: out.append("⛔ V > 4 m/s: verifica erosión/abrasión y disipación.")
            out.append(f"Bordo libre sugerido F ≈ {max(0.15, 0.2*yy):.3f} {U.L}; altura total ≈ {yy+max(0.15,0.2*yy):.3f} {U.L}")
            for lvl, m in rr["alerts"]: out.append(("⛔ " if lvl == "red" else "⚠ ") + m)
            self.d_txt.delete("1.0", "end"); self.d_txt.insert("end", "\n".join(out) + "\n")
        except Exception as e:
            messagebox.showerror("Diseño", str(e))

    # --------------------------- tablas de autores ------------------------
    def _build_tables(self):
        inner = ttk.Notebook(self.t_tab); inner.pack(fill="both", expand=True, padx=4, pady=4)
        for k in LAW_ORDER:
            law = LAWS[k]; f = ttk.Frame(inner); inner.add(f, text=law.author.split("/")[-1][:18])
            head = ttk.Frame(f); head.pack(fill="x", pady=4)
            ttk.Label(head, text=f"{law.author} ({law.year})",
                      font=("Segoe UI", 11, "bold")).pack(anchor="w", padx=6)
            try:
                img = tk.PhotoImage(data=latex_png(law.formula, fontsize=13))
                self.images.append(img); ttk.Label(head, image=img).pack(anchor="w", padx=6)
            except Exception:
                ttk.Label(head, text=law.formula).pack(anchor="w", padx=6)
            tv = ttk.Treeview(f, columns=law.cols, show="headings", height=14)
            for c in law.cols:
                tv.heading(c, text=c); tv.column(c, width=260 if law.cols.index(c) == 0 else 120,
                                                 anchor="w" if law.cols.index(c) == 0 else "e")
            for row in law.rows: tv.insert("", "end", values=row)
            tv.pack(fill="both", expand=True, padx=6, pady=4)
            tx = tk.Text(f, height=5, wrap="word", bg="#f4f6f8", font=("Segoe UI", 9))
            tx.insert("end", law.note); tx.configure(state="disabled"); tx.pack(fill="x", padx=6, pady=4)

    # -------------------------------- teoría ------------------------------
    def _on_tab(self, _):
        if self.nb.index(self.nb.select()) == 5 and not self.theory_built:
            self._build_theory(); self.theory_built = True

    def _build_theory(self):
        bar = ttk.Frame(self.t_the); bar.pack(fill="x")
        ttk.Button(bar, text="💾 Exportar teoría + resultados (HTML/MathJax)",
                   command=self.report).pack(side="left", padx=6, pady=4)
        ttk.Label(bar, text="Ecuaciones renderizadas con mathtext; el HTML usa MathJax.",
                  foreground="#555").pack(side="left")
        fr = ttk.Frame(self.t_the); fr.pack(fill="both", expand=True)
        tx = tk.Text(fr, wrap="word", bg="white", font=("Segoe UI", 10), padx=14, pady=10)
        sc = ttk.Scrollbar(fr, orient="vertical", command=tx.yview)
        tx.configure(yscrollcommand=sc.set)
        tx.pack(side="left", fill="both", expand=True); sc.pack(side="left", fill="y")
        tx.tag_configure("h1", font=("Segoe UI", 13, "bold"), foreground="#0b3d91",
                         spacing1=12, spacing3=6)
        tx.tag_configure("p", font=("Segoe UI", 10), spacing3=4)
        for kind, content in DOC:
            if kind == "p": tx.insert("end", content + "\n", "p")
            elif kind == "h1": tx.insert("end", content + "\n", "h1")
            else:
                try:
                    img = tk.PhotoImage(data=latex_png(content, fontsize=13))
                    self.images.append(img); tx.image_create("end", image=img); tx.insert("end", "\n")
                except Exception:
                    tx.insert("end", content + "\n", "p")
        tx.configure(state="disabled")

    # ------------------------------- exportes -----------------------------
    def csv_curves(self):
        if not hasattr(self, "curve"): return
        f = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not f: return
        ys, Es, Qs, Fs = self.curve
        with open(f, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow([f"y [{U.L}]", f"E [{U.L}]", f"Q [{U.Q}]", "Fr"])
            for a, b, c, d in zip(ys, Es, Qs, Fs): w.writerow([a, b, c, d])
        messagebox.showinfo("OK", "Curvas exportadas.")

    def csv_profile(self):
        if not self.gvf_data: messagebox.showwarning("Atención", "Primero simula un perfil."); return
        f = filedialog.asksaveasfilename(defaultextension=".csv", filetypes=[("CSV", "*.csv")])
        if not f: return
        xs, ys = self.gvf_data; r = self.res
        with open(f, "w", newline="", encoding="utf-8") as fh:
            w = csv.writer(fh); w.writerow(["x", "y", "V", "Fr", "E", "Sf"])
            for x, y in zip(xs, ys):
                A = r["g"].A(y)
                w.writerow([x, y, r["Q"] / A if A > 0 else 0,
                            math.sqrt(froude2(r["g"], y, r["Q"], r["alpha"], r["cos"])),
                            energy(r["g"], y, r["Q"], r["alpha"], r["cos"]),
                            r["law"].Sf(r["g"], y, r["Q"], r["p"])])
        messagebox.showinfo("OK", "Perfil exportado.")

    def report(self):
        f = filedialog.asksaveasfilename(defaultextension=".html", filetypes=[("HTML", "*.html")])
        if not f: return
        r = self.res
        html = ["<!DOCTYPE html><html lang='es'><head><meta charset='utf-8'>",
                "<title>Reporte HidroCanal Pro</title>",
                "<script src='https://cdn.jsdelivr.net/npm/mathjax@3/es5/tex-mml-chtml.js'></script>",
                "<style>body{font-family:Segoe UI,Arial;max-width:1050px;margin:24px auto;line-height:1.5}"
                "table{border-collapse:collapse;margin:10px 0}td,th{border:1px solid #bbb;padding:5px 9px}"
                "h2{color:#0b3d91;border-bottom:2px solid #0b3d91}.red{background:#ffebee;color:#b71c1c;"
                "padding:8px;border-left:5px solid #c62828}.orange{background:#fff3e0;color:#e65100;"
                "padding:8px;border-left:5px solid #ef6c00}img{max-width:100%}</style></head><body>",
                f"<h1>HidroCanal Pro — Reporte</h1><p>{datetime.datetime.now():%Y-%m-%d %H:%M} · "
                f"Unidades: {U.system}</p>"]
        if r and "error" not in r:
            html.append("<h2>1. Datos y resultados</h2><table>")
            html.append(f"<tr><th>Sección</th><td>{r['g'].label} — {r['g'].desc()}</td></tr>")
            html.append(f"<tr><th>Ley</th><td>{r['law'].author} ({r['law'].year}) — " +
                        ", ".join(f"{k}={v:g}" for k, v in r["p"].items()) + "</td></tr>")
            for k, lab in (("y", "Tirante y"), ("Q", "Caudal Q"), ("A", "Área A"), ("P", "Perímetro P"),
                           ("R", "Radio hidráulico R"), ("T", "Ancho superficial T"), ("Dh", "Prof. hidráulica D_h"),
                           ("V", "Velocidad V"), ("Fr", "Froude Fr"), ("E", "Energía específica E"),
                           ("Sf", "Pendiente de energía Sf"), ("S0", "Pendiente S0"), ("Re", "Reynolds Re")):
                html.append(f"<tr><th>{lab}</th><td>{r[k]:.6g}</td></tr>")
            for k, lab in (("yc", "Tirante crítico"), ("Emin", "E mínima"), ("yn", "Tirante normal"),
                           ("Sc", "Pendiente crítica"), ("profile", "Perfil GVF")):
                if r.get(k) is not None:
                    v = r[k]; html.append(f"<tr><th>{lab}</th><td>{v if isinstance(v,str) else f'{v:.6g}'}</td></tr>")
            html.append(f"<tr><th>Régimen</th><td>{r['regime']}</td></tr>")
            if "ratio" in r: html.append(f"<tr><th>Llenado y/D</th><td>{r['ratio']:.4f}</td></tr>")
            html.append("</table>")
            for name, v in r.get("alt", []):
                if abs(v - r["y"]) > 1e-6: html.append(f"<p>Tirante alterno {name}: <b>{v:.5f}</b></p>")
            for name, v in r.get("conj", []):
                if abs(v - r["y"]) > 1e-6: html.append(f"<p>Tirante conjugado {name}: <b>{v:.5f}</b></p>")
            for lvl, m in r.get("alerts", []): html.append(f"<div class='{lvl}'>{m}</div>")
            html.append("<h2>2. Gráficas</h2><img src='data:image/png;base64," + fig_b64(self.fig) + "'>")
            if self.gvf_data:
                html.append("<h2>3. Perfil simulado</h2><img src='data:image/png;base64," + fig_b64(self.fig2) + "'>")
        html.append("<h2>4. Fundamentos y deducciones</h2>")
        for kind, c in DOC:
            if kind == "h1": html.append(f"<h3>{c}</h3>")
            elif kind == "p": html.append(f"<p>{c}</p>")
            else: html.append("<div>\\[" + c.strip("$") + "\\]</div>")
        html.append("</body></html>")
        with open(f, "w", encoding="utf-8") as fh: fh.write("\n".join(html))
        webbrowser.open("file://" + os.path.abspath(f))


if __name__ == "__main__":
    try:
        App().mainloop()
    except tk.TclError as e:
        print("Error de entorno gráfico (tkinter):", e)