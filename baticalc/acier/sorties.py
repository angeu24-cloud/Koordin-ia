"""Sorties du module charpente : note de calcul HTML, planches DXF / PDF et nomenclature.

Planche 1 : portique type (élévation cotée, profilés, bracons, pannes) et détail de pied de poteau.
Planche 2 : vue en plan de la toiture (files, pannes, liernes, contreventement), élévation de long-pan
            et nomenclature / métré de la charpente.
"""
from __future__ import annotations

import math
from pathlib import Path

from ..plans_soutenement import AL, MARGIN, View, _dim, _doc, _frame, _pl, _t, _to_pdf
from .portique import HangarResult

CALQUES = {"ACIER": 5, "ACIER_AXE": 4, "PANNES": 3, "LIERNES": 6, "CONTREV": 1, "BETON": 8}


def _fr(v, n=2):
    return f"{v:,.{n}f}".replace(",", " ").replace(".", ",")


# ------------------------------------------------------------------ note HTML
def note_html(r: HangarResult, projet: str = "") -> str:
    h, v, po, pa, cv, pi, mt = r.hangar, r.vent, r.portique, r.pannes, r.contreventement, r.pieds, r.metre
    ok = lambda b: '<b style="color:#1d7f46">vérifié</b>' if b else '<b style="color:#b42318">NON vérifié</b>'  # noqa: E731
    f = _fr
    pente_deg = math.degrees(math.atan(h["pente"] / 100))
    data = (("Type d'ouvrage", "préau ouvert (toiture isolée)" if h["type"] == "preau" else "bâtiment fermé (bardé)"),
            ("Portée entre axes des poteaux", f"{f(h['portee'])} m"), ("Hauteur des poteaux", f"{f(h['hauteur'])} m"),
            ("Pente des versants", f"{f(h['pente'], 1)} % ({f(pente_deg, 1)}°)"),
            ("Longueur", f"{f(h['longueur'])} m — {mt['n_portiques']} portiques à {f(mt['entraxe_m'])} m"),
            ("Débord de toiture", f"{f(h['debord'])} m"), ("Pieds de poteaux", h["pieds"]),
            ("Acier", f"{h['acier']} (fy = {235 if h['acier'] == 'S235' else 275 if h['acier'] == 'S275' else 355} MPa)"),
            ("Couverture + divers", f"{f(h['g_couverture'] + h['g_divers'])} kN/m² ; pannes {f(r.charges['g_pannes_kN_m2'], 3)} kN/m²"),
            ("Entretien de toiture (catégorie H)", f"{f(h['q_toiture'])} kN/m²"),
            ("Vent", f"vb = {f(v['vb'], 0)} m/s, terrain {v['terrain']}, z = {f(v['z'])} m → qp = {f(v['qp'], 3)} kN/m² "
                     f"(ce = {f(v['ce'], 3)})"))
    rows = "".join(f"<tr><td>{a}</td><td>{b}</td></tr>" for a, b in data)
    cp = "".join(f"<tr><td>{k}</td><td>{f(x) if isinstance(x, float) else x}</td></tr>"
                 for k, x in v.items() if k.startswith("cp"))

    def barre(nom, b):
        return (f"<tr><td>{nom}</td><td>{b['profil']}</td><td>{b['combinaison']}</td><td>{f(b['NEd'])}</td>"
                f"<td>{f(b['MEd'])}</td><td>{f(b['VEd'])}</td><td>χy = {f(b['chi_y'], 3)} ; χz = {f(b['chi_z'], 3)} ; "
                f"χLT = {f(b['chi_LT'], 3)}</td><td>{f(b['ratio_section'], 3)}</td><td>{f(b['ratio_661'], 3)} / "
                f"{f(b['ratio_662'], 3)}</td><td>{ok(b['ratio'] <= 1)}</td></tr>")
    combos = "".join(
        f"<tr><td>{n}</td><td>{f(c['poteau_g']['N'])} / {f(c['poteau_d']['N'])}</td>"
        f"<td>{f(max(c['poteau_g']['M'], c['poteau_d']['M']))}</td><td>{f(max(c['traverse_g']['M'], c['traverse_d']['M']))}</td>"
        f"<td>{'—' if c['alpha_cr'] is None else f(c['alpha_cr'], 1)}</td><td>{f(c['fleche_faitage_mm'], 1)}</td>"
        f"<td>{f(c['deplacement_tete_mm'], 1)}</td></tr>" for n, c in po["combinaisons"].items())
    reac = "".join(f"<tr><td>{n}</td>" + "".join(f"<td>{f(rr[s]['N'])}</td><td>{f(rr[s]['H'])}</td><td>{f(rr[s]['M'])}</td>"
                                                for s in ("gauche", "droite")) + "</tr>" for n, rr in r.reactions.items())
    if cv["systeme"] == "encastrement":
        cvt = (f"<p>{cv['description']}. Effort longitudinal ELU {f(cv['F_long_ELU_kN'])} kN, soit "
               f"{f(cv['F_par_poteau_kN'])} kN par poteau ; Mz en pied {f(cv['Mz_pied_kNm'])} kN·m ≤ Mz,Rd "
               f"{f(cv['Mz_Rd'])} kN·m ; taux N/(χz·Npl) + 1,5·Mz/Mz,Rd = {f(cv['ratio'], 3)} {ok(cv['ok'])}.</p>")
    else:
        pv, pl = cv["poutre_au_vent"], cv["palees"]
        cvt = (f"<p>{cv['description']}. Effort longitudinal ELU {f(cv['F_long_ELU_kN'])} kN.</p><table>"
               f"<tr><th>Élément</th><th>N diagonale (kN)</th><th>Tirant</th><th>Nt,Rd (kN)</th><th>Taux</th></tr>"
               f"<tr><td>Poutre au vent (panneaux {f(pv['panneau_m'])} m)</td><td>{f(pv['N_diag_kN'])}</td><td>{pv['rond']}</td>"
               f"<td>{f(pv['Nt_Rd'], 1)}</td><td>{f(pv['ratio'], 3)} {ok(pv['ratio'] <= 1)}</td></tr>"
               f"<tr><td>Palées de long-pan</td><td>{f(pl['N_diag_kN'])}</td><td>{pl['rond']}</td><td>{f(pl['Nt_Rd'], 1)}</td>"
               f"<td>{f(pl['ratio'], 3)} {ok(pl['ratio'] <= 1)}</td></tr></table>")
    met = [("Poteaux", mt["poteaux"]["profil"], f"{mt['poteaux']['nombre']} × {f(mt['poteaux']['longueur_u_m'])} m", mt["poteaux"]["kg"]),
           ("Traverses", mt["traverses"]["profil"], f"{mt['traverses']['nombre']} × {f(mt['traverses']['longueur_u_m'], 3)} m", mt["traverses"]["kg"]),
           ("Pannes", mt["pannes"]["profil"], f"{mt['pannes']['nombre']} files × {f(mt['pannes']['longueur_m'])} m", mt["pannes"]["kg"]),
           ("Liernes", mt["liernes"]["designation"], f"{mt['liernes']['nombre']} u", mt["liernes"]["kg"]),
           ("Contreventement", "ronds filetés + tendeurs" if mt["contreventement_kg"] else "—", "", mt["contreventement_kg"]),
           ("Platines de pied", pi["platine"], f"{2 * mt['n_portiques']} u", mt["platines_kg"]),
           ("Assemblages (platines d'about, goussets, boulons)", "forfait", "", mt["assemblages_kg"])]
    met_rows = "".join(f"<tr><td>{a}</td><td>{b}</td><td>{c}</td><td style='text-align:right'>{f(d, 0)}</td></tr>" for a, b, c, d in met)
    notes = "".join(f"<li>{n}</li>" for n in r.notes)
    return f"""<!doctype html><html lang=fr><head><meta charset=utf-8><title>Charpente métallique</title><style>
body {{ font: 10pt/1.45 "DejaVu Sans", Arial, sans-serif; color:#1c2430; max-width: 960px; margin: 20px auto; }}
h1 {{ color:#1f4e79; font-size:16pt }} h2 {{ color:#1f4e79; font-size:12pt; border-bottom:2px solid #1f4e79; margin-top:18px }}
table {{ border-collapse:collapse; width:100%; margin:6px 0 }} td, th {{ border:1px solid #9aa8b7; padding:4px 6px; vertical-align:top }}
th {{ background:#1f4e79; color:#fff; text-align:left }}</style></head><body>
<h1>NOTE DE CALCUL — CHARPENTE MÉTALLIQUE</h1>
<p>{projet + " — " if projet else ""}Portiques à deux versants en profilés laminés. Règlements : NF EN 1990, NF EN 1991-1-1,
NF EN 1991-1-4, NF EN 1993-1-1 et 1-8. Résultat global : {ok(r.ok)}.</p>
<h2>1. Données et hypothèses</h2><table>{rows}</table>
<h2>2. Coefficients de pression du vent</h2><table>{cp}</table>
<h2>3. Analyse du portique</h2>
<p>Analyse élastique au premier ordre (barres découpées), défaut d'aplomb équivalent φ·V (EC3 5.3.2) dans toutes les
combinaisons ELU. Facteur critique de flambement global par analyse de stabilité linéaire : αcr = {f(po['alpha_cr'], 1)}
({"≥ 10 : 1er ordre suffisant" if po['alpha_cr'] >= 10 else "effets du 2nd ordre par amplification des moments"}).
Toiture catégorie H : l'entretien ne se cumule pas au vent (ψ0 = 0).</p>
<table><tr><th>Combinaison</th><th>N poteaux g / d (kN)</th><th>M poteau max (kN·m)</th><th>M traverse max (kN·m)</th>
<th>αcr</th><th>Flèche faîtage (mm)</th><th>Dépl. tête (mm)</th></tr>{combos}</table>
<h2>4. Vérification des barres (EC3 6.2 et 6.3)</h2>
<table><tr><th>Barre</th><th>Profilé</th><th>Combinaison</th><th>NEd</th><th>MEd</th><th>VEd</th><th>Flambement / déversement</th>
<th>Section</th><th>(6.61) / (6.62)</th><th>Résultat</th></tr>{barre("Poteaux", po["poteau"])}{barre("Traverses", po["traverse"])}</table>
<p>Poteaux : longueurs de flambement h = {f(h['hauteur'])} m dans les deux plans, déversement sur h (C1 = {f(po['poteau']['C1'])}).
Traverses : flambement dans le plan sur la longueur de versant, hors plan et déversement entre bracons ({f(po['bracons_m'])} m).
Flèche au faîtage {f(po['fleche_mm'], 1)} mm ≤ L/{h['fleche_traverse']:g} = {f(po['fleche_lim_mm'], 1)} mm ;
déplacement en tête {f(po['deplacement_mm'], 1)} mm ≤ h/{h['deplacement_tete']:g} = {f(po['deplacement_lim_mm'], 1)} mm.</p>
<h2>5. Pannes</h2>
<p>{pa['profil']} isostatiques de {f(pa['portee_m'])} m, entraxe {f(pa['entraxe_m'], 3)} m ({pa['nb_par_versant']} par versant),
{pa['liernes']} lierne(s) par travée ; coefficients locaux nets {f(pa['cp_local'][0])} / {f(pa['cp_local'][1])}.
Charge ELU descendante {f(pa['q_elu_descendant'])} kN/m, soulèvement {f(pa['q_elu_soulevement'])} kN/m ;
MEd = {f(pa['My_Ed'])} kN·m (Mpl,Rd = {f(pa['Mpl_y_Rd'])}, Mb,Rd soulèvement = {f(pa['Mb_Rd_soulevement'])}) ;
flexion déviée {f(pa['ratio_descendant'], 3)}, soulèvement {f(pa['ratio_soulevement'], 3)} ;
flèche {f(pa['fleche_mm'], 1)} ≤ {f(pa['fleche_lim_mm'], 0)} mm — {ok(pa['ok'])}.</p>
<h2>6. Stabilité longitudinale</h2>{cvt}
<h2>7. Pieds de poteaux et réactions</h2>
<p>Pieds {pi['type']} : platine {pi['platine']}, {pi['tiges']}. Enveloppe ELU : compression {f(pi['N_compression_kN'])} kN,
soulèvement {f(pi['N_soulevement_kN'])} kN, H = {f(pi['H_kN'])} kN, M = {f(pi['M_kNm'])} kN·m. Effort par tige
{f(pi['T_tige_kN'])} kN ≤ Ft,Rd {f(pi['Ft_Rd_kN'], 1)} kN ; épaisseur requise : compression {f(pi['t_compression_mm'], 1)} mm,
traction {f(pi['t_traction_mm'], 1)} mm (fjd = {f(pi['fjd_MPa'], 1)} MPa) ; {pi['beche']} — {ok(pi['ok'])}.</p>
<p>Réactions par pied de poteau (kN, kN·m ; N &gt; 0 en compression), à reprendre pour le calcul des massifs :</p>
<table><tr><th rowspan=2>Combinaison</th><th colspan=3>Pied gauche</th><th colspan=3>Pied droit</th></tr>
<tr><th>N</th><th>H</th><th>M</th><th>N</th><th>H</th><th>M</th></tr>{reac}</table>
<h2>8. Métré de la charpente</h2>
<table><tr><th>Ouvrage</th><th>Désignation</th><th>Quantité</th><th>Masse (kg)</th></tr>{met_rows}
<tr><th colspan=3>TOTAL CHARPENTE</th><th style='text-align:right'>{f(mt['total_kg'], 0)} kg</th></tr></table>
<p>Surface couverte {f(mt['surface_couverte_m2'], 1)} m² — ratio {f(mt['ratio_kg_m2'], 1)} kg/m². Couverture en bac acier
{f(mt['couverture_bac_m2'], 1)} m² (recouvrements compris) ; peinture anticorrosion ≈ {f(mt['peinture_m2'], 0)} m² ;
{mt['tiges_ancrage_u']} tiges d'ancrage.</p>
<h2>9. Remarques</h2><ul>{notes}</ul></body></html>"""


# ------------------------------------------------------------------ plans
def _ajoute_calques(doc):
    for n, c in CALQUES.items():
        if n not in doc.layers:
            doc.layers.add(n, color=c)
    doc.layers.get("ACIER_AXE").dxf.linetype = "CENTER"


def _echelle(dim_m: float, place_mm: float) -> int:
    for s in (20, 25, 50, 75, 100, 125, 150, 200, 250, 300, 400, 500):
        if dim_m * 1000 / s <= place_mm:
            return s
    return 500


def _profil_i(m, v: View, x, y0, y1, prof, layer="ACIER"):
    """Poteau en élévation : deux traits de semelle de part et d'autre de l'axe."""
    hh = prof["h"] / 2
    _pl(m, [v.p(x - hh, y0), v.p(x - hh, y1)], layer)
    _pl(m, [v.p(x + hh, y0), v.p(x + hh, y1)], layer)


def _planche_portique(r: HangarResult, info: dict):
    from .profils import profil
    h = r.hangar
    doc = _doc()
    _ajoute_calques(doc)
    m = doc.modelspace()
    L, hc = h["portee"], h["hauteur"]
    hr = hc + L / 2 * h["pente"] / 100
    deb = h["debord"]
    s = _echelle(L + 2 * deb + 3.5, 245)
    v = View(MARGIN + 30, 70, s)
    pot, trav = profil(r.portique["poteau"]["profil"]), profil(r.portique["traverse"]["profil"])
    t = h["pente"] / 100
    # axes et barres
    for x in (0, L):
        _pl(m, [v.p(x, -0.3), v.p(x, hc + 0.4)], "ACIER_AXE")
    _profil_i(m, v, 0, 0, hc, {"h": pot.h})
    _profil_i(m, v, L, 0, hc, {"h": pot.h})
    ht = trav.h / math.cos(math.atan(t))
    for sgn, x0 in ((1, -deb), (-1, L + deb)):
        xa, ya = x0, hc - deb * t
        xb, yb = L / 2, hr
        _pl(m, [v.p(xa, ya), v.p(xb, yb)], "ACIER")
        _pl(m, [v.p(xa, ya - ht), v.p(xb, yb - ht)], "ACIER")
        _pl(m, [v.p(xa, ya), v.p(xa, ya - ht)], "ACIER")
    _pl(m, [v.p(-0.6, 0), v.p(L + 0.6, 0)], "BETON")
    # pannes (repères le long des versants)
    pa = r.pannes
    n = pa["nb_par_versant"]
    for side in (0, 1):
        for k in range(n):
            xk = (L / 2) * k / (n - 1) if n > 1 else 0
            x = xk if side == 0 else L - xk
            y = hc + xk * t
            cx, cy = v.p(x, y)
            ph = 1000 / s * 0.12
            _pl(m, [(cx - ph / 3, cy), (cx + ph / 3, cy), (cx + ph / 3, cy + ph), (cx - ph / 3, cy + ph)], "PANNES", close=True)
    # cotes
    _dim(m, v, (0, 0), (L, 0), (0, -1.0))
    _dim(m, v, (0, 0), (0, hc), (-1.2, 0), vertical=True)
    _dim(m, v, (L, 0), (L, hr), (L + deb + 1.0, 0), vertical=True)
    if deb:
        _dim(m, v, (-deb, hc), (0, hc), (0, hc + 0.9))
    # étiquettes
    _t(m, f"{pot.nom}", *v.p(0.25, hc / 2), 2.6)
    _t(m, f"{pot.nom}", *v.p(L - 0.25, hc / 2), 2.6, al=AL.BOTTOM_RIGHT)
    _t(m, f"Traverses {trav.nom}", *v.p(L / 4, hc + L / 4 * t + 0.35), 2.6, al=AL.BOTTOM_CENTER)
    _t(m, f"Pannes {pa['profil']} e = {_fr(pa['entraxe_m'])} m", *v.p(3 * L / 4, hc + L / 4 * t + 0.35), 2.6, al=AL.BOTTOM_CENTER)
    _t(m, f"Pente {_fr(h['pente'], 1)} %", *v.p(L / 2, hr + 0.5), 2.4, al=AL.BOTTOM_CENTER)
    _t(m, f"PORTIQUE TYPE — 1/{s}", *v.p(L / 2, -2.2), 3.5, al=AL.TOP_CENTER)
    _t(m, f"Bracons au droit des pannes, entraxe {_fr(r.portique['bracons_m'])} m (zones d'about)",
       *v.p(L / 2, -2.2 - 6 * s / 1000), 2.2, al=AL.TOP_CENTER)
    # détail pied de poteau
    pi = r.pieds
    bp, hp, tp = (float(x) / 1000 for x in pi["platine"].replace(" mm", "").split(" × "))
    sd = 10
    vd = View(345, 175, sd)
    _pl(m, [vd.p(-hp / 2, 0), vd.p(hp / 2, 0), vd.p(hp / 2, tp), vd.p(-hp / 2, tp)], "ACIER", close=True)
    _profil_i(m, vd, 0, tp, tp + 0.25, {"h": pot.h})
    _t(m, pot.nom, *vd.p(pot.h / 2 + 0.02, tp + 0.20), 2.2)
    _pl(m, [vd.p(-hp / 2 - 0.05, 0), vd.p(-hp / 2 - 0.05, -0.45), vd.p(hp / 2 + 0.05, -0.45), vd.p(hp / 2 + 0.05, 0)], "BETON")
    dt = int(pi["tiges"].split("M")[1].split()[0]) / 1000
    xt = hp / 2 - 0.05 if h["pieds"] == "encastres" else 0.06
    for x in (-xt, xt):
        _pl(m, [vd.p(x, tp + 0.03), vd.p(x, -0.40)], "CONTREV")
    _t(m, f"DÉTAIL PIED DE POTEAU — 1/{sd}", *vd.p(0, -0.55), 3.0, al=AL.TOP_CENTER)
    _t(m, f"Platine {pi['platine']}", *vd.p(0, -0.55 - 0.06), 2.2, al=AL.TOP_CENTER)
    _t(m, pi["tiges"].split(",")[0] + f" (Ø{dt * 1000:.0f})", *vd.p(0, -0.55 - 0.11), 2.2, al=AL.TOP_CENTER)
    _t(m, "Calage + mortier sans retrait 30 mm", *vd.p(0, -0.55 - 0.16), 2.0, al=AL.TOP_CENTER)
    _t(m, pi["beche"][0].upper() + pi["beche"][1:], *vd.p(0, -0.55 - 0.20), 2.0, al=AL.TOP_CENTER)
    _frame(m, "Portique type — détail pied de poteau", f"1/{s}, 1/{sd}", 1, 2, info)
    return doc


def _planche_toiture(r: HangarResult, info: dict):
    h, mt = r.hangar, r.metre
    doc = _doc()
    _ajoute_calques(doc)
    m = doc.modelspace()
    L, Lg, deb = h["portee"], h["longueur"], h["debord"]
    n = mt["n_portiques"]
    e = mt["entraxe_m"]
    s = _echelle(max(Lg + 3, (L + 2 * deb + 3) * 1.9), 250)
    v = View(MARGIN + 25, 150, s)
    # files de portiques
    for i in range(n):
        y = 0
        x = i * e
        _pl(m, [v.p(x, -deb - 0.4), v.p(x, L + deb + 0.4)], "ACIER_AXE")
        _pl(m, [v.p(x, -deb), v.p(x, L + deb)], "ACIER")
        cx, cy = v.p(x, -deb - 1.0)
        m.add_circle((cx, cy), 3.0, dxfattribs={"layer": "TEXTES"})
        _t(m, str(i + 1), cx, cy, 2.6, al=AL.MIDDLE_CENTER)
    # pannes
    pa = r.pannes
    k = pa["nb_par_versant"]
    for side in (0, 1):
        for j in range(k):
            yk = (L / 2) * j / (k - 1) if k > 1 else 0
            y = yk if side == 0 else L - yk
            _pl(m, [v.p(0, y), v.p(Lg, y)], "PANNES")
    if deb:
        for y in (-deb, L + deb):
            _pl(m, [v.p(0, y), v.p(Lg, y)], "PANNES")
    # liernes
    nl = pa["liernes"]
    for i in range(n - 1):
        for q in range(1, nl + 1):
            x = i * e + e * q / (nl + 1)
            _pl(m, [v.p(x, 0), v.p(x, L)], "LIERNES")
    # contreventement
    cv = r.contreventement
    if cv["systeme"] == "croix":
        a = cv["poutre_au_vent"]["panneau_m"]
        np_ = max(1, round(L / 2 / a))
        for i0 in (0, n - 2):
            x0, x1 = i0 * e, (i0 + 1) * e
            for side in (0, 1):
                for j in range(np_):
                    ya = (L / 2) * j / np_
                    yb = (L / 2) * (j + 1) / np_
                    if side:
                        ya, yb = L - ya, L - yb
                    _pl(m, [v.p(x0, ya), v.p(x1, yb)], "CONTREV")
                    _pl(m, [v.p(x0, yb), v.p(x1, ya)], "CONTREV")
        leg = f"Contreventement : poutre au vent {cv['poutre_au_vent']['rond']} et palées {cv['palees']['rond']} (travées de rive)"
    else:
        leg = "Stabilité longitudinale : poteaux encastrés en pied (pas de croix)"
    off = 9.0 * s / 1000                                # 9 mm papier sous les repères de files
    _dim(m, v, (0, -deb), (e, -deb), (0, -deb - 1.0 - off)) if n > 2 else None
    _dim(m, v, (0, -deb), (Lg, -deb), (0, -deb - 1.0 - 2 * off))
    _dim(m, v, (Lg, 0), (Lg, L), (Lg + 1.2, 0), vertical=True)
    _t(m, f"VUE EN PLAN DE LA TOITURE — 1/{s}", *v.p(Lg / 2, L + deb + 1.0), 3.5, al=AL.BOTTOM_CENTER)
    yl = -deb - 1.0 - 3 * off
    _t(m, f"{n} portiques à {_fr(e)} m — pannes {pa['profil']} ({2 * k} files), {nl} lierne(s) Ø12 par travée (magenta)", *v.p(0, yl), 2.4)
    _t(m, leg + " (rouge)", *v.p(0, yl - 5 * s / 1000), 2.4)
    # nomenclature
    rows = [("Repère", "Désignation", "Qté", "kg"),
            ("P", mt["poteaux"]["profil"] + f" L = {_fr(mt['poteaux']['longueur_u_m'])} m", str(mt["poteaux"]["nombre"]), _fr(mt["poteaux"]["kg"], 0)),
            ("T", mt["traverses"]["profil"] + f" L = {_fr(mt['traverses']['longueur_u_m'])} m", str(mt["traverses"]["nombre"]), _fr(mt["traverses"]["kg"], 0)),
            ("Pa", mt["pannes"]["profil"] + f" L = {_fr(mt['pannes']['longueur_m'])} m", str(mt["pannes"]["nombre"]), _fr(mt["pannes"]["kg"], 0)),
            ("Li", "Liernes Ø12", str(mt["liernes"]["nombre"]), _fr(mt["liernes"]["kg"], 0)),
            ("C", "Contreventement", "", _fr(mt["contreventement_kg"], 0)),
            ("Pl", "Platines " + r.pieds["platine"], str(2 * n), _fr(mt["platines_kg"], 0)),
            ("As", "Assemblages, boulonnerie", "", _fr(mt["assemblages_kg"], 0)),
            ("", "TOTAL", "", _fr(mt["total_kg"], 0) + " kg"),
            ("", f"Ratio {_fr(mt['ratio_kg_m2'], 1)} kg/m² — bac {_fr(mt['couverture_bac_m2'], 0)} m²", "", "")]
    x0, y0 = 250.0, 135.0
    cols = (14, 100, 16, 30)
    for i, row in enumerate(rows):
        y = y0 - i * 7
        xx = x0
        for w, txt in zip(cols, row):
            _pl(m, [(xx, y), (xx + w, y), (xx + w, y - 7), (xx, y - 7)], "CADRE", close=True)
            _t(m, txt, xx + 1.5, y - 5, 2.3)
            xx += w
    _t(m, "NOMENCLATURE DE LA CHARPENTE", x0, y0 + 3, 3.0)
    _frame(m, "Vue en plan de la toiture — nomenclature", f"1/{s}", 2, 2, info)
    return doc


def plans(r: HangarResult, out_dir, info: dict | None = None) -> dict:
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    h = r.hangar
    info = dict(info or {})
    info.setdefault("projet", "Charpente métallique")
    info.setdefault("ouvrage", ("Préau" if h["type"] == "preau" else "Hangar") +
                    f" {_fr(h['portee'], 2)} × {_fr(h['longueur'], 2)} m — portiques {r.portique['poteau']['profil']} / "
                    f"{r.portique['traverse']['profil']}")
    docs = [_planche_portique(r, info), _planche_toiture(r, info)]
    names = ["01_portique_type.dxf", "02_toiture_nomenclature.dxf"]
    files = []
    for d, n in zip(docs, names):
        d.saveas(out / n)
        files.append(str(out / n))
    pdf = out / "plans_charpente.pdf"
    _to_pdf(docs, pdf)
    return {"dxf": files, "pdf": str(pdf)}
