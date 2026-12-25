# -*- coding: utf-8 -*-
"""Données du tableau de bord anti-gaspillage (page sur mesure, OWL + Chart.js).
Lecture seule : cette méthode ne modifie aucune donnée."""

from datetime import datetime, time, timedelta

import pytz

from odoo import api, fields, models


class AntiGaspillageDashboard(models.AbstractModel):
    _name = 'anti.gaspillage.dashboard'
    _description = 'Données du tableau de bord anti-gaspillage'

    def _debut_jour_utc(self, jour):
        """Minuit (heure locale de l'utilisateur) converti en UTC, comme Odoo stocke les dates."""
        tz = pytz.timezone(self.env.user.tz or 'Africa/Tunis')
        return tz.localize(datetime.combine(jour, time.min)).astimezone(pytz.utc).replace(tzinfo=None)

    def _ventes(self, debut, fin=None):
        domaine = [('state', '=', 'sale'), ('date_order', '>=', debut)]
        if fin:
            domaine.append(('date_order', '<', fin))
        commandes = self.env['sale.order'].search(domaine)
        return len(commandes), round(sum(commandes.mapped('amount_untaxed')), 3)

    @api.model
    def get_data(self):
        aujourdhui = fields.Date.context_today(self)
        debut_jour = self._debut_jour_utc(aujourdhui)
        debut_mois = self._debut_jour_utc(aujourdhui.replace(day=1))
        Lot = self.env['anti.gaspillage']
        Report = self.env['sale.report']

        # ---------------- KPI ----------------
        produits = self.env['product.product'].search([('sale_ok', '=', True), ('detailed_type', '=', 'product')])
        dispo = Lot.search([('state', '=', 'available'), ('lot_id', '!=', False)], order='expiration_date asc, product_id')
        tous = Lot.search([])
        nb_jour, ca_jour = self._ventes(debut_jour)
        nb_mois, ca_mois = self._ventes(debut_mois)

        previsions = self.env['anti.gaspillage.prevision'].search([('date', '>=', '2026-01-01')])
        derniere_date = max(previsions.mapped('date')) if previsions else False
        dernieres = previsions.filtered(lambda p: p.date == derniere_date).sorted('quantite_cible', reverse=True)

        kpi = {
            'stock_dispo': sum(produits.mapped('qty_available')),
            'lots': len(dispo),
            'valeur_a_ecouler': round(sum(dispo.mapped('total_value')), 3),
            'ca_jour': ca_jour,
            'commandes_jour': nb_jour,
            'ca_mois': ca_mois,
            'commandes_mois': nb_mois,
            'sauvees': sum(tous.mapped('quantite_sauvee')),
            'valeur_sauvee': round(sum(tous.mapped('valeur_vendue')), 3),
            'jetees': sum(tous.mapped('quantite_jetee')),
            'valeur_perdue': round(sum(tous.mapped('valeur_jetee')), 3),
            'a_preparer': sum(dernieres.mapped('a_preparer_odoo')),
            'date_prevision': fields.Date.to_string(derniere_date) if derniere_date else '',
            'aujourdhui': fields.Date.to_string(aujourdhui),
            'devise': self.env.company.currency_id.symbol or 'DT',
        }

        # ---------------- Graphiques ----------------
        # Ventes des 30 derniers jours (chiffre d'affaires par jour)
        debut_30 = self._debut_jour_utc(aujourdhui - timedelta(days=29))
        commandes = self.env['sale.order'].search([('state', '=', 'sale'), ('date_order', '>=', debut_30)])
        par_jour = {}
        for c in commandes:
            jour = fields.Datetime.context_timestamp(self, c.date_order).date()
            par_jour[jour] = par_jour.get(jour, 0.0) + c.amount_untaxed
        jours = [aujourdhui - timedelta(days=i) for i in range(29, -1, -1)]
        ventes_jour = {'labels': [j.strftime('%d/%m') for j in jours],
                       'values': [round(par_jour.get(j, 0.0), 3) for j in jours]}

        # Chiffre d'affaires par catégorie et top produits (année 2026)
        dom_2026 = [('state', '=', 'sale'), ('date', '>=', '2026-01-01 00:00:00')]
        cats = Report.read_group(dom_2026, ['price_subtotal:sum'], ['categ_id'], lazy=False)
        categories = {'labels': [c['categ_id'][1] if c['categ_id'] else 'Sans catégorie' for c in cats],
                      'values': [round(c['price_subtotal'], 3) for c in cats]}
        prods = Report.read_group(dom_2026, ['price_subtotal:sum', 'product_uom_qty:sum'], ['product_id'],
                                  orderby='price_subtotal desc', lazy=False)
        top = {'labels': [p['product_id'][1].split('] ')[-1] for p in prods if p['product_id']],
               'ca': [round(p['price_subtotal'], 3) for p in prods if p['product_id']],
               'qte': [p['product_uom_qty'] for p in prods if p['product_id']]}

        # Pièces à écouler par jour de péremption, par produit (barres empilées)
        dates = sorted({l.expiration_date for l in dispo if l.expiration_date})
        noms_produits = sorted({l.product_id.name for l in dispo})
        peremption = {'labels': [d.strftime('%d/%m') for d in dates], 'datasets': []}
        for nom in noms_produits:
            peremption['datasets'].append({
                'label': nom,
                'data': [sum(l.quantity for l in dispo if l.product_id.name == nom and l.expiration_date == d)
                         for d in dates]})

        # Bilan : disponible / vendu / jeté (quantités)
        bilan = {'labels': ['Disponible', 'Vendu à prix réduit', 'Jeté (rebut)'],
                 'values': [sum(dispo.mapped('quantity')), kpi['sauvees'], kpi['jetees']]}

        # Prévision Big Data : quantité cible contre stock Odoo non périmé
        prevision = {'labels': [p.article.title() for p in dernieres[:8]],
                     'cible': [p.quantite_cible for p in dernieres[:8]],
                     'stock': [p.stock_odoo for p in dernieres[:8]]}

        # Lots les plus urgents
        lots = [{'id': l.id, 'produit': l.product_id.name, 'lot': l.lot_id.name or '',
                 'quantite': l.quantity, 'date': l.expiration_date.strftime('%d/%m') if l.expiration_date else '',
                 'jours': l.days_to_expiry, 'reduction': l.discount, 'prix': l.price,
                 'publie': l.price_published} for l in dispo[:8]]

        return {'kpi': kpi, 'ventes_jour': ventes_jour, 'categories': categories, 'top': top,
                'peremption': peremption, 'bilan': bilan, 'prevision': prevision, 'lots': lots}
