# -*- coding: utf-8 -*-
{
    'name': 'Anti-Gaspillage Alimentaire',
    'version': '17.0.1.5.0',
    'summary': 'Écouler les produits proches de la péremption et suivre les prévisions Big Data',
    'description': """
Module de gestion anti-gaspillage alimentaire
=============================================
* Liste des produits à écouler (lot, quantité, date de péremption).
* Réduction calculée automatiquement selon le nombre de jours avant péremption.
* Prix réduit calculé automatiquement à partir du prix de vente du produit.
* Création automatique des lignes à partir des lots en stock proches de la péremption.
* Tâche planifiée quotidienne : mise à jour des réductions et passage en « Périmé ».
* Prix réduit appliqué en vente via la liste de prix « Promotions anti-gaspillage ».
* Envoi du stock par lot et des ventes confirmées vers le Big Data (MongoDB).
* Ordre de fabrication créé depuis une prévision (nomenclature du produit).
* Mise au rebut des lots périmés et bilan vendu à prix réduit / jeté.
* Prévisions de demande issues de la partie Big Data (Spark MLlib / MongoDB).
* Tableau de bord Odoo : lots à écouler, bilan, prévisions et ventes 2026 sur un écran.
    """,
    'author': 'Étudiantes',
    'category': 'Inventory',
    'license': 'LGPL-3',
    'depends': ['base', 'stock', 'sale', 'product_expiry', 'mrp', 'board'],
    'data': [
        'security/ir.model.access.csv',
        'data/ir_cron.xml',
        'data/pricelist.xml',
        'data/ir_cron_bigdata.xml',
        'views/anti_gaspillage_views.xml',
        'views/prevision_views.xml',
        'views/dashboard_views.xml',
        'views/menus.xml',
    ],
    'assets': {
        'web.assets_backend': [
            'anti_gaspillage/static/src/dashboard.scss',
            'anti_gaspillage/static/src/dashboard/ga_dashboard.scss',
            'anti_gaspillage/static/src/dashboard/ga_dashboard.xml',
            'anti_gaspillage/static/src/dashboard/ga_dashboard.js',
        ],
    },
    'installable': True,
    'application': True,
}
