# -*- coding: utf-8 -*-
"""Prévisions de demande produites par la partie Big Data (Spark MLlib),
lues dans MongoDB (base anti_gaspillage, collection recommandations)."""

import logging
from datetime import datetime, time

from odoo import api, fields, models, _
from odoo.exceptions import UserError

_logger = logging.getLogger(__name__)

MONGO_URI_DEFAUT = 'mongodb://localhost:27018'


class AntiGaspillagePrevision(models.Model):
    _name = 'anti.gaspillage.prevision'
    _description = 'Prévision de demande (Big Data)'
    _order = 'date desc, prevision desc'
    _rec_name = 'article'

    date = fields.Date(string='Date prévue', required=True)
    article = fields.Char(string='Article (dataset)', required=True)
    product_id = fields.Many2one('product.product', string='Produit Odoo',
                                 compute='_compute_product_id', store=True, readonly=False)
    prevision = fields.Float(string='Demande prévue')
    mae = fields.Float(string='Erreur moyenne (MAE)')
    marge_securite = fields.Float(string='Marge de sécurité')
    quantite_cible = fields.Float(string='Quantité cible')
    stock_utilisable = fields.Float(string='Stock utilisable (Big Data)')
    quantite_a_preparer = fields.Float(string='Quantité à préparer')
    reduction_proposee = fields.Float(string='Réduction proposée (%)')
    production_id = fields.Many2one('mrp.production', string='Ordre de fabrication', readonly=True, copy=False)
    production_state = fields.Selection(related='production_id.state', string='État de l\'OF')
    stock_odoo = fields.Float(string='Stock Odoo non périmé', compute='_compute_stock_odoo')
    a_preparer_odoo = fields.Float(
        string='À préparer (stock Odoo)', compute='_compute_stock_odoo',
        help='Quantité cible moins le stock disponible actuellement dans Odoo.')

    _sql_constraints = [
        ('date_article_uniq', 'unique(date, article)', 'Une seule prévision par article et par date.'),
    ]

    @api.depends('article')
    def _compute_product_id(self):
        Product = self.env['product.product']
        for rec in self:
            if rec.article and not rec.product_id:
                rec.product_id = Product.search([('name', '=ilike', rec.article.strip())], limit=1)

    @api.depends('product_id', 'quantite_cible')
    def _compute_stock_odoo(self):
        """Stock utilisable = quantités en stock dont le lot n'est pas périmé (comme le Big Data)."""
        today = fields.Date.context_today(self)
        Quant = self.env['stock.quant'].sudo()
        for rec in self:
            stock = 0.0
            if rec.product_id:
                for q in Quant.search([('product_id', '=', rec.product_id.id), ('location_id.usage', '=', 'internal')]):
                    exp = q.lot_id.expiration_date
                    if not exp or fields.Datetime.context_timestamp(self, exp).date() >= today:
                        stock += q.quantity
            rec.stock_odoo = stock
            rec.a_preparer_odoo = max(0.0, rec.quantite_cible - stock) if rec.product_id else 0.0

    def action_create_production(self):
        """Crée et confirme un ordre de fabrication de la quantité à préparer (stock Odoo non périmé déduit)."""
        creees = self.env['mrp.production']
        for rec in self:
            if rec.production_id or not rec.product_id:
                continue
            qte = rec.a_preparer_odoo
            if qte <= 0:
                continue
            bom = self.env['mrp.bom']._bom_find(rec.product_id)[rec.product_id]
            if not bom:
                raise UserError(_("%s n'a pas de nomenclature : impossible de créer l'ordre de fabrication.",
                                  rec.product_id.display_name))
            of = self.env['mrp.production'].create({
                'product_id': rec.product_id.id, 'product_qty': qte, 'bom_id': bom.id,
                'product_uom_id': rec.product_id.uom_id.id,
                'date_start': datetime.combine(rec.date, time(4, 0)) if rec.date else fields.Datetime.now(),
                'origin': _('Prévision Big Data du %s', rec.date)})
            of.action_confirm()
            rec.production_id = of
            creees |= of
        if not creees:
            raise UserError(_("Aucun ordre créé : rien à préparer, pas de produit Odoo, ou OF déjà créé."))
        if len(creees) == 1:
            return {'type': 'ir.actions.act_window', 'res_model': 'mrp.production', 'res_id': creees.id,
                    'view_mode': 'form', 'target': 'current'}
        return {'type': 'ir.actions.act_window', 'res_model': 'mrp.production', 'name': _('Ordres créés'),
                'domain': [('id', 'in', creees.ids)], 'view_mode': 'tree,form'}

    def action_export_mongodb(self):
        """Bouton « Envoyer au Big Data » : stock par lot + ventes confirmées -> MongoDB."""
        n_stock, n_ventes = self.env['anti.gaspillage.export'].exporter()
        return {
            'type': 'ir.actions.client', 'tag': 'display_notification',
            'params': {'title': _('Envoi vers le Big Data'),
                       'message': _('%s ligne(s) de stock et %s ligne(s) de vente envoyées dans MongoDB.', n_stock, n_ventes),
                       'type': 'success'},
        }

    def action_import_mongodb(self):  # bouton d'en-tête de liste : self = lignes sélectionnées (souvent vide)
        """Lit la collection MongoDB « recommandations » et met à jour les prévisions."""
        try:
            from pymongo import MongoClient
        except ImportError:
            raise UserError(_("La bibliothèque Python « pymongo » n'est pas installée "
                              "dans le Python d'Odoo."))
        uri = self.env['ir.config_parameter'].sudo().get_param(
            'anti_gaspillage.mongo_uri', MONGO_URI_DEFAUT)
        try:
            client = MongoClient(uri, serverSelectionTimeoutMS=4000)
            docs = list(client['anti_gaspillage']['recommandations'].find({}, {'_id': 0}))
            client.close()
        except Exception as e:
            raise UserError(_("MongoDB n'est pas joignable (%s). Lance DEMARRER_MONGODB.bat.\n\n%s", uri, e))

        crees = maj = 0
        for d in docs:
            date = d.get('date')
            date = date.date() if hasattr(date, 'date') else date
            vals = {
                'date': date,
                'article': d.get('article'),
                'prevision': d.get('prevision') or 0.0,
                'mae': d.get('MAE') or 0.0,
                'marge_securite': d.get('marge_securite') or 0.0,
                'quantite_cible': d.get('quantite_cible') or 0.0,
                'stock_utilisable': d.get('stock_utilisable') or 0.0,
                'quantite_a_preparer': d.get('quantite_a_preparer') or 0.0,
                'reduction_proposee': d.get('reduction_proposee') or 0.0,
            }
            existant = self.search([('date', '=', vals['date']), ('article', '=', vals['article'])], limit=1)
            if existant:
                existant.write(vals)
                maj += 1
            else:
                self.create(vals)
                crees += 1
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Import depuis MongoDB'),
                'message': _('%s prévision(s) créée(s), %s mise(s) à jour.', crees, maj),
                'type': 'success',
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }


class AntiGaspillageExport(models.AbstractModel):
    """Envoi des données d'Odoo vers le Big Data (MongoDB) : stock par lot et ventes confirmées."""
    _name = 'anti.gaspillage.export'
    _description = 'Export Odoo vers le Big Data'

    @api.model
    def _client_mongo(self):
        try:
            from pymongo import MongoClient
        except ImportError:
            raise UserError(_("La bibliothèque Python « pymongo » n'est pas installée dans le Python d'Odoo."))
        uri = self.env['ir.config_parameter'].sudo().get_param('anti_gaspillage.mongo_uri', MONGO_URI_DEFAUT)
        try:
            client = MongoClient(uri, serverSelectionTimeoutMS=4000)
            client.admin.command('ping')
        except Exception as e:
            raise UserError(_("MongoDB n'est pas joignable (%s). Lance DEMARRER_MONGODB.bat.\n\n%s", uri, e))
        return client

    @api.model
    def _documents(self):
        today = fields.Date.context_today(self)
        maintenant = fields.Datetime.now()
        stock = []
        quants = self.env['stock.quant'].sudo().search([('location_id.usage', '=', 'internal'), ('quantity', '>', 0)])
        for q in quants:
            exp = q.lot_id.expiration_date
            jour_exp = fields.Datetime.context_timestamp(self, exp).date() if exp else None
            stock.append({
                'article': (q.product_id.name or '').strip().upper(),
                'produit_odoo': q.product_id.display_name,
                'lot': q.lot_id.name or None,
                'emplacement': q.location_id.complete_name,
                'quantite': q.quantity,
                'date_peremption': datetime.combine(jour_exp, time()) if jour_exp else None,
                'jours_avant_peremption': (jour_exp - today).days if jour_exp else None,
                'exporte_le': maintenant,
            })
        ventes = []
        lignes = self.env['sale.order.line'].sudo().search([
            ('state', 'in', ('sale', 'done')), ('display_type', '=', False), ('product_id', '!=', False)])
        for l in lignes:
            jour = fields.Datetime.context_timestamp(self, l.order_id.date_order).date()
            ventes.append({
                'date': datetime.combine(jour, time()),
                'article': (l.product_id.name or '').strip().upper(),
                'produit_odoo': l.product_id.display_name,
                'quantite': l.product_uom_qty,
                'prix_unitaire': l.price_unit,
                'commande': l.order_id.name,
                'origine': l.order_id.origin or None,
                'exporte_le': maintenant,
            })
        return stock, ventes

    @api.model
    def exporter(self):
        stock, ventes = self._documents()
        client = self._client_mongo()
        db = client['anti_gaspillage']
        db['stock_odoo'].delete_many({})
        if stock:
            db['stock_odoo'].insert_many(stock)
        db['ventes_odoo'].delete_many({})
        if ventes:
            db['ventes_odoo'].insert_many(ventes)
        client.close()
        return len(stock), len(ventes)

    @api.model
    def _cron_export(self):
        try:
            self.exporter()
        except Exception as e:  # MongoDB arrêté : on réessaiera au prochain passage
            _logger.warning("Export Big Data impossible : %s", e)
