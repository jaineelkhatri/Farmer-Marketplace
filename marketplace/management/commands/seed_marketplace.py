"""Management command to seed sample farmers, buyers, products, enquiries, and orders."""

from datetime import datetime, timezone

from django.contrib.auth.models import User
from django.core.management.base import BaseCommand

from marketplace.db import (
    buyers_col,
    enquiries_col,
    ensure_indexes,
    farmers_col,
    orders_col,
    products_col,
    users_col,
)


class Command(BaseCommand):
    help = 'Seed the Rural Produce Marketplace MongoDB collections and Django users with sample data.'

    def add_arguments(self, parser):
        parser.add_argument(
            '--clear',
            action='store_true',
            help='Clear existing marketplace MongoDB collections before seeding.',
        )

    def handle(self, *args, **options):
        ensure_indexes()
        if options['clear']:
            users_col().delete_many({})
            farmers_col().delete_many({})
            buyers_col().delete_many({})
            products_col().delete_many({})
            orders_col().delete_many({})
            enquiries_col().delete_many({})
            self.stdout.write(self.style.WARNING('Cleared existing MongoDB collections.'))

        now = datetime.now(timezone.utc)

        # Admin
        admin_user, created = User.objects.get_or_create(
            username='admin',
            defaults={'email': 'admin@ruralmarket.local', 'first_name': 'Portal Admin', 'is_staff': True, 'is_superuser': True},
        )
        if created:
            admin_user.set_password('admin123')
            admin_user.save()
        users_col().update_one(
            {'django_user_id': admin_user.id},
            {
                '$setOnInsert': {
                    'django_user_id': admin_user.id,
                    'username': 'admin',
                    'full_name': 'Portal Admin',
                    'email': 'admin@ruralmarket.local',
                    'phone': '+91 90000 00000',
                    'location': 'Headquarters',
                    'role': 'admin',
                    'bio': 'Marketplace Administrator',
                    'created_at': now,
                    'updated_at': now,
                }
            },
            upsert=True,
        )

        # Farmers
        farmers_seed = [
            ('farmer_ramesh', 'Ramesh Patel', 'ramesh@farm.local', '+91 98765 11111', 'Anand, Gujarat'),
            ('farmer_sita', 'Sita Devi', 'sita@farm.local', '+91 98765 22222', 'Nashik, Maharashtra'),
        ]
        farmer_users = {}
        for uname, fname, email, phone, loc in farmers_seed:
            u, created = User.objects.get_or_create(
                username=uname,
                defaults={'email': email, 'first_name': fname},
            )
            if created:
                u.set_password('farmer123')
                u.save()
            farmer_users[uname] = (u, fname, phone, loc)
            doc = {
                'django_user_id': u.id,
                'username': uname,
                'full_name': fname,
                'email': email,
                'phone': phone,
                'location': loc,
                'role': 'farmer',
                'bio': 'Local produce grower',
                'created_at': now,
                'updated_at': now,
            }
            users_col().update_one({'django_user_id': u.id}, {'$setOnInsert': doc}, upsert=True)
            farmers_col().update_one({'django_user_id': u.id}, {'$setOnInsert': doc}, upsert=True)

        # Buyers
        buyers_seed = [
            ('buyer_anita', 'Anita Sharma', 'anita@buyer.local', '+91 98765 33333', 'Ahmedabad, Gujarat'),
            ('buyer_vikram', 'Vikram Rao', 'vikram@buyer.local', '+91 98765 44444', 'Pune, Maharashtra'),
        ]
        buyer_users = {}
        for uname, fname, email, phone, loc in buyers_seed:
            u, created = User.objects.get_or_create(
                username=uname,
                defaults={'email': email, 'first_name': fname},
            )
            if created:
                u.set_password('buyer123')
                u.save()
            buyer_users[uname] = (u, fname, phone, email)
            doc = {
                'django_user_id': u.id,
                'username': uname,
                'full_name': fname,
                'email': email,
                'phone': phone,
                'location': loc,
                'role': 'buyer',
                'bio': 'Wholesale & retail produce buyer',
                'created_at': now,
                'updated_at': now,
            }
            users_col().update_one({'django_user_id': u.id}, {'$setOnInsert': doc}, upsert=True)
            buyers_col().update_one({'django_user_id': u.id}, {'$setOnInsert': doc}, upsert=True)

        if products_col().count_documents({}) == 0:
            ramesh, r_name, r_phone, r_loc = farmer_users['farmer_ramesh']
            sita, s_name, s_phone, s_loc = farmer_users['farmer_sita']
            sample_products = [
                {
                    'crop_name': 'Organic Basmati Rice',
                    'category': 'Grains',
                    'available_quantity': 500.0,
                    'price_per_kg': 85.0,
                    'quality_grade': 'Organic',
                    'status': 'Available',
                    'harvest_date': '2026-11-15',
                    'location': r_loc,
                    'description': 'Aromatic long-grain organic basmati harvested naturally.',
                    'farmer_id': ramesh.id,
                    'farmer_name': r_name,
                    'farmer_phone': r_phone,
                    'created_at': now,
                    'updated_at': now,
                },
                {
                    'crop_name': 'Fresh Red Onions',
                    'category': 'Vegetables',
                    'available_quantity': 1200.0,
                    'price_per_kg': 32.0,
                    'quality_grade': 'A',
                    'status': 'Available',
                    'harvest_date': '2026-11-28',
                    'location': s_loc,
                    'description': 'Firm, dry-cured Nashik red onions ideal for bulk storage.',
                    'farmer_id': sita.id,
                    'farmer_name': s_name,
                    'farmer_phone': s_phone,
                    'created_at': now,
                    'updated_at': now,
                },
                {
                    'crop_name': 'Alphonso Mangoes',
                    'category': 'Fruits',
                    'available_quantity': 180.0,
                    'price_per_kg': 160.0,
                    'quality_grade': 'A',
                    'status': 'Available',
                    'harvest_date': '2026-11-20',
                    'location': s_loc,
                    'description': 'Sweet, naturally ripened Grade A mangoes.',
                    'farmer_id': sita.id,
                    'farmer_name': s_name,
                    'farmer_phone': s_phone,
                    'created_at': now,
                    'updated_at': now,
                },
                {
                    'crop_name': 'Toor Dal (Pigeon Peas)',
                    'category': 'Pulses',
                    'available_quantity': 350.0,
                    'price_per_kg': 110.0,
                    'quality_grade': 'Standard',
                    'status': 'Available',
                    'harvest_date': '2026-11-10',
                    'location': r_loc,
                    'description': 'Clean, unpolished farm-fresh toor dal.',
                    'farmer_id': ramesh.id,
                    'farmer_name': r_name,
                    'farmer_phone': r_phone,
                    'created_at': now,
                    'updated_at': now,
                },
                {
                    'crop_name': 'Turmeric Fingers',
                    'category': 'Spices',
                    'available_quantity': 95.0,
                    'price_per_kg': 140.0,
                    'quality_grade': 'Organic',
                    'status': 'Available',
                    'harvest_date': '2026-11-05',
                    'location': r_loc,
                    'description': 'High-curcumin sun-dried turmeric.',
                    'farmer_id': ramesh.id,
                    'farmer_name': r_name,
                    'farmer_phone': r_phone,
                    'created_at': now,
                    'updated_at': now,
                },
            ]
            inserted = products_col().insert_many(sample_products)
            first_prod_id = str(inserted.inserted_ids[0])
            second_prod_id = str(inserted.inserted_ids[1])

            anita, a_name, a_phone, a_email = buyer_users['buyer_anita']
            vikram, v_name, v_phone, v_email = buyer_users['buyer_vikram']

            enquiries_col().insert_many([
                {
                    'product_id': first_prod_id,
                    'crop_name': 'Organic Basmati Rice',
                    'farmer_id': ramesh.id,
                    'farmer_name': r_name,
                    'buyer_id': anita.id,
                    'buyer_name': a_name,
                    'buyer_phone': a_phone,
                    'buyer_email': a_email,
                    'requested_quantity': 100.0,
                    'contact_preference': 'Phone',
                    'message': 'Can you offer a bulk discount for 100 kg?',
                    'status': 'Open',
                    'farmer_reply': '',
                    'created_at': now,
                    'updated_at': now,
                },
                {
                    'product_id': second_prod_id,
                    'crop_name': 'Fresh Red Onions',
                    'farmer_id': sita.id,
                    'farmer_name': s_name,
                    'buyer_id': vikram.id,
                    'buyer_name': v_name,
                    'buyer_phone': v_phone,
                    'buyer_email': v_email,
                    'requested_quantity': 200.0,
                    'contact_preference': 'Email',
                    'message': 'Is transport available to Pune?',
                    'status': 'Replied',
                    'farmer_reply': 'Yes, we can arrange pickup or local tempo delivery.',
                    'created_at': now,
                    'updated_at': now,
                },
            ])

            orders_col().insert_many([
                {
                    'product_id': first_prod_id,
                    'crop_name': 'Organic Basmati Rice',
                    'farmer_id': ramesh.id,
                    'farmer_name': r_name,
                    'buyer_id': anita.id,
                    'buyer_name': a_name,
                    'buyer_phone': a_phone,
                    'quantity_kg': 25.0,
                    'price_per_kg': 85.0,
                    'total_price': 2125.0,
                    'delivery_address': 'Satellite Road, Ahmedabad',
                    'notes': 'Deliver before 5 PM',
                    'status': 'Pending',
                    'created_at': now,
                    'updated_at': now,
                },
                {
                    'product_id': second_prod_id,
                    'crop_name': 'Fresh Red Onions',
                    'farmer_id': sita.id,
                    'farmer_name': s_name,
                    'buyer_id': vikram.id,
                    'buyer_name': v_name,
                    'buyer_phone': v_phone,
                    'quantity_kg': 50.0,
                    'price_per_kg': 32.0,
                    'total_price': 1600.0,
                    'delivery_address': 'Kothrud, Pune',
                    'notes': '50kg gunny bags',
                    'status': 'Completed',
                    'created_at': now,
                    'updated_at': now,
                },
            ])

        self.stdout.write(self.style.SUCCESS('Marketplace seeded successfully.'))
