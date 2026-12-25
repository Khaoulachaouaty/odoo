# -*- coding: utf-8 -*-
"""Produits à écouler avant péremption (modèle anti.gaspillage)."""

from datetime import datetime, time, timedelta

from odoo import api, fields, models, _
from odoo.exceptions import ValidationError

# Règle de réduction selon le nombre de jours restant avant la péremption
# (jours restants maximum -> réduction en %)
REGLE_REDUCTION = [
    (0, 50.0),   # périme aujourd'hui      -> -50 %
    (1, 30.0),   # périme demain           -> -30 %
    (2, 20.0),   # périme dans 2 jours     -> -20 %
]
JOURS_ALERTE = 2  # lots pris en compte par « Charger depuis le stock »


class AntiGaspillage(models.Model):
    _name = 'anti.gaspillage'
    _description = 'Produit anti-gaspillage'
    _order = 'expiration_date asc, id desc'

    name = fields.Char(string='Référence', compute='_compute_name', store=True)
    product_id = fields.Many2one('product.product', string='Produit Odoo', required=True)
    lot_id = fields.Many2one(
        'stock.lot', string='Lot',
        domain="[('product_id', '=', product_id)]")
    quantity = fields.Float(string='Quantité disponible', required=True, default=1.0,
                            digits='Product Unit of Measure')
    uom_id = fields.Many2one(related='product_id.uom_id', string='Unité')
    expiration_date = fields.Date(
        string='Date de péremption', compute='_compute_expiration_date',
        store=True, readonly=False)
    days_to_expiry = fields.Integer(string='Jours restants', compute='_compute_days_to_expiry')

    currency_id = fields.Many2one('res.currency', default=lambda self: self.env.company.currency_id)
    original_price = fields.Float(string='Prix normal', related='product_id.lst_price')
    discount = fields.Float(
        string='Réduction (%)', compute='_compute_discount', store=True, readonly=False,
        help="Calculée automatiquement selon les jours restants ; modifiable à la main.")
    price = fields.Float(string='Prix réduit', compute='_compute_price', store=True)
    total_value = fields.Float(string='Valeur à écouler', compute='_compute_price', store=True)

    state = fields.Selection([
        ('available', 'Disponible'),
        ('sold', 'Vendu'),
        ('expired', 'Périmé'),
        ('scrapped', 'Jeté (rebut)'),
    ], string='État', default='available', required=True)
    note = fields.Text(string='Remarque')
    scrap_id = fields.Many2one('stock.scrap', string='Rebut Odoo', readonly=True, copy=False)
    valeur_vendue = fields.Float(string='Valeur vendue à prix réduit', compute='_compute_bilan', store=True)
    valeur_jetee = fields.Float(string='Valeur jetée', compute='_compute_bilan', store=True)
    quantite_jetee = fields.Float(string='Quantité jetée', compute='_compute_bilan', store=True)
    quantite_sauvee = fields.Float(string='Quantité sauvée (vendue)', compute='_compute_bilan', store=True)
    price_published = fields.Boolean(
        string='Prix réduit appliqué en vente', default=False, copy=False,
        help="Si coché, le prix réduit est appliqué dans la liste de prix "
             "« Promotions anti-gaspillage » utilisée pour les ventes.")

    # ------------------------------------------------------------------
    # Calculs automatiques
    # ------------------------------------------------------------------
    @api.depends('product_id', 'lot_id', 'expiration_date')
    def _compute_name(self):
        for rec in self:
            parts = [rec.product_id.display_name or _('Nouveau')]
            if rec.lot_id:
                parts.append(_('lot %s', rec.lot_id.name))
            if rec.expiration_date:
                parts.append(fields.Date.to_string(rec.expiration_date))
            rec.name = ' — '.join(parts)

    @api.depends('lot_id', 'lot_id.expiration_date')
    def _compute_expiration_date(self):
        for rec in self:
            if rec.lot_id and rec.lot_id.expiration_date:
                rec.expiration_date = rec.lot_id.expiration_date.date()
            elif not rec.expiration_date:
                rec.expiration_date = False

    @api.depends('expiration_date')
    def _compute_days_to_expiry(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.days_to_expiry = (rec.expiration_date - today).days if rec.expiration_date else 0

    @api.depends('expiration_date')
    def _compute_discount(self):
        today = fields.Date.context_today(self)
        for rec in self:
            rec.discount = self._discount_for(rec.expiration_date, today)

    @api.model
    def _discount_for(self, expiration_date, today):
        if not expiration_date:
            return 0.0
        jours = (expiration_date - today).days
        if jours < 0:
            return 0.0  # périmé : ne doit plus être vendu
        for jours_max, reduction in REGLE_REDUCTION:
            if jours <= jours_max:
                return reduction
        return 0.0

    @api.depends('product_id.lst_price', 'discount', 'quantity')
    def _compute_price(self):
        for rec in self:
            rec.price = round(rec.product_id.lst_price * (1 - rec.discount / 100.0), 2)
            rec.total_value = round(rec.price * rec.quantity, 2)

    @api.depends('state', 'quantity', 'price', 'original_price')
    def _compute_bilan(self):
        for rec in self:
            vendu = rec.state == 'sold'
            jete = rec.state == 'scrapped'
            rec.valeur_vendue = round(rec.quantity * rec.price, 2) if vendu else 0.0
            rec.quantite_sauvee = rec.quantity if vendu else 0.0
            rec.valeur_jetee = round(rec.quantity * rec.original_price, 2) if jete else 0.0
            rec.quantite_jetee = rec.quantity if jete else 0.0

    # ------------------------------------------------------------------
    # Contrôles
    # ------------------------------------------------------------------
    @api.constrains('quantity')
    def _check_quantity(self):
        for rec in self:
            if rec.quantity <= 0:
                raise ValidationError(_('La quantité doit être strictement positive.'))

    @api.constrains('discount')
    def _check_discount(self):
        for rec in self:
            if not 0 <= rec.discount <= 100:
                raise ValidationError(_('La réduction doit être comprise entre 0 et 100 %.'))

    # ------------------------------------------------------------------
    # Boutons
    # ------------------------------------------------------------------
    def action_mark_sold(self):
        self.write({'state': 'sold'})
        self._sync_pricelist()

    def action_mark_expired(self):
        self.write({'state': 'expired'})
        self._sync_pricelist()

    def action_scrap(self):
        """Met au rebut (stock.scrap Odoo) la quantité d'un lot périmé : elle sort du stock."""
        for rec in self:
            if rec.state not in ('expired', 'available') or rec.scrap_id:
                continue
            if rec.state == 'available' and rec.days_to_expiry >= 0:
                raise ValidationError(_("%s n'est pas périmé : on ne jette pas un produit encore vendable.", rec.name))
            quant = self.env['stock.quant'].search([
                ('product_id', '=', rec.product_id.id), ('lot_id', '=', rec.lot_id.id),
                ('location_id.usage', '=', 'internal'), ('quantity', '>', 0)], limit=1)
            qte = min(rec.quantity, quant.quantity) if quant else 0.0
            if qte <= 0:
                raise ValidationError(_("Plus de stock pour %s : rien à mettre au rebut.", rec.name))
            scrap = self.env['stock.scrap'].create({
                'product_id': rec.product_id.id, 'lot_id': rec.lot_id.id or False,
                'scrap_qty': qte, 'product_uom_id': rec.product_id.uom_id.id,
                'location_id': quant.location_id.id, 'origin': _('Anti-gaspillage : %s', rec.name)})
            scrap.action_validate()
            if scrap.state != 'done':
                scrap.do_scrap()
            rec.write({'state': 'scrapped', 'scrap_id': scrap.id, 'quantity': qte, 'price_published': False})
        self._sync_pricelist()

    def action_reset(self):
        if self.filtered('scrap_id'):
            raise ValidationError(_("Un lot déjà mis au rebut ne peut pas redevenir disponible."))
        self.write({'state': 'available'})
        self._sync_pricelist()

    def action_apply_price(self):
        """Applique le prix réduit dans la liste de prix de vente « Promotions anti-gaspillage »."""
        a_appliquer = self.filtered(lambda r: r.state == 'available' and r.discount > 0)
        if not a_appliquer:
            raise ValidationError(_("Aucune ligne disponible avec une réduction à appliquer."))
        a_appliquer.write({'price_published': True})
        a_appliquer._sync_pricelist()

    def action_remove_price(self):
        self.write({'price_published': False})
        self._sync_pricelist()

    # ------------------------------------------------------------------
    # Liste de prix « Promotions anti-gaspillage »
    # ------------------------------------------------------------------
    @api.model
    def _activer_listes_de_prix(self):
        """Active l'option Ventes > Listes de prix (même effet que la case dans les Paramètres)."""
        groupe = self.env.ref('product.group_product_pricelist')
        self.env.ref('base.group_user').sudo().write({'implied_ids': [(4, groupe.id)]})

    @api.model
    def _get_pricelist(self):
        pricelist = self.env.ref('anti_gaspillage.pricelist_anti_gaspillage', raise_if_not_found=False)
        if not pricelist:
            pricelist = self.env['product.pricelist'].create({'name': 'Promotions anti-gaspillage'})
        return pricelist

    def _sync_pricelist(self):
        """Une règle de prix par produit : le prix réduit de la ligne appliquée qui périme en premier,
        valable jusqu'à la fin de son jour de péremption. Sans ligne appliquée, la règle est supprimée."""
        pricelist = self._get_pricelist()
        Item = self.env['product.pricelist.item'].sudo()
        for product in self.mapped('product_id'):
            ligne = self.search([('product_id', '=', product.id), ('state', '=', 'available'),
                                 ('price_published', '=', True), ('discount', '>', 0)],
                                order='expiration_date asc, id asc', limit=1)
            regle = Item.search([('pricelist_id', '=', pricelist.id), ('product_id', '=', product.id)])
            if not ligne:
                regle.unlink()
                continue
            fin = datetime.combine(ligne.expiration_date, time(23, 59, 59)) if ligne.expiration_date else False
            vals = {'pricelist_id': pricelist.id, 'applied_on': '0_product_variant',
                    'product_tmpl_id': product.product_tmpl_id.id, 'product_id': product.id,
                    'compute_price': 'fixed', 'fixed_price': ligne.price, 'date_end': fin}
            if regle:
                regle[:1].write(vals)
                (regle - regle[:1]).unlink()
            else:
                Item.create(vals)

    def action_import_from_stock(self):  # bouton d'en-tête de liste : self = lignes sélectionnées (souvent vide)
        """Crée une ligne pour chaque lot en stock qui périme dans JOURS_ALERTE jours ou moins."""
        self._cron_update_discounts()   # d'abord : périmés + réductions du jour
        limite = fields.Datetime.now() + timedelta(days=JOURS_ALERTE + 1)
        quants = self.env['stock.quant'].search([
            ('location_id.usage', '=', 'internal'),
            ('quantity', '>', 0),
            ('lot_id', '!=', False),
            ('lot_id.expiration_date', '!=', False),
            ('lot_id.expiration_date', '<', limite),
        ])
        deja = set(self.search([('lot_id', '!=', False)]).mapped('lot_id').ids)  # lot déjà suivi
        par_lot = {}
        for q in quants:
            if q.lot_id.id in deja:
                continue
            par_lot.setdefault(q.lot_id, 0.0)
            par_lot[q.lot_id] += q.quantity
        vals = [{'product_id': lot.product_id.id, 'lot_id': lot.id, 'quantity': qty}
                for lot, qty in par_lot.items()]
        nouveaux = self.create(vals) if vals else self.browse()
        nouveaux.filtered(lambda r: r.days_to_expiry < 0).write({'state': 'expired'})
        return {
            'type': 'ir.actions.client',
            'tag': 'display_notification',
            'params': {
                'title': _('Chargement depuis le stock'),
                'message': _('%s ligne(s) créée(s) à partir des lots proches de la péremption.', len(nouveaux)),
                'type': 'success' if nouveaux else 'info',
                'next': {'type': 'ir.actions.client', 'tag': 'reload'},
            },
        }

    def action_refresh(self):
        """Bouton « Mettre à jour » : applique tout de suite la règle du jour."""
        self._cron_update_discounts()
        return {'type': 'ir.actions.client', 'tag': 'reload'}

    # ------------------------------------------------------------------
    # Tâche planifiée (chaque jour)
    # ------------------------------------------------------------------
    @api.model
    def _cron_update_discounts(self):
        today = fields.Date.context_today(self)
        disponibles = self.search([('state', '=', 'available')])
        for rec in disponibles:
            if rec.expiration_date and rec.expiration_date < today:
                rec.state = 'expired'
            else:
                rec.discount = self._discount_for(rec.expiration_date, today)
        disponibles._sync_pricelist()   # met à jour (ou retire) les prix réduits en vente
        disponibles.filtered(lambda r: r.state == 'expired' and r.price_published).write({'price_published': False})
