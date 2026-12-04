"""Unit tests for Rural Produce Marketplace using unittest.mock for MongoDB."""

from __future__ import annotations

import re
import threading
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from datetime import datetime, timezone
from unittest.mock import patch

from bson import ObjectId
from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse

from marketplace.forms import EnquiryForm, OrderForm, ProductForm, RegistrationForm


class FakeCursor:
    """Minimal in-memory cursor supporting sort() and limit()."""

    def __init__(self, docs):
        self._docs = list(docs)

    def sort(self, key, direction=1):
        reverse_order = direction == -1
        self._docs.sort(key=lambda d: d.get(key) or '', reverse=reverse_order)
        return self

    def limit(self, count):
        self._docs = self._docs[:count]
        return self

    def __iter__(self):
        return iter(self._docs)


class FakeCollection:
    """Thread-safe in-memory MongoDB collection mock supporting common PyMongo operations."""

    def __init__(self):
        self.docs: list[dict] = []
        self._lock = threading.Lock()

    def _matches(self, doc: dict, query: dict) -> bool:
        if not query:
            return True
        for key, cond in query.items():
            if key == '$or':
                if not any(self._matches(doc, sub) for sub in cond):
                    return False
                continue
            val = doc.get(key)
            if isinstance(cond, dict):
                if '$gte' in cond and (val is None or val < cond['$gte']):
                    return False
                if '$lte' in cond and (val is None or val > cond['$lte']):
                    return False
                if '$in' in cond and val not in cond['$in']:
                    return False
                if '$regex' in cond:
                    flags = re.IGNORECASE if 'i' in cond.get('$options', '') else 0
                    if not re.search(cond['$regex'], str(val or ''), flags):
                        return False
            else:
                if val != cond:
                    return False
        return True

    def _apply_update(self, doc: dict, update: dict) -> None:
        if '$inc' in update:
            for k, v in update['$inc'].items():
                doc[k] = (doc.get(k) or 0) + v
        if '$set' in update:
            for k, v in update['$set'].items():
                doc[k] = v

    def insert_one(self, doc: dict):
        with self._lock:
            copy_doc = deepcopy(doc)
            copy_doc.setdefault('_id', ObjectId())
            self.docs.append(copy_doc)
            return type('InsertResult', (), {'inserted_id': copy_doc['_id']})()

    def find_one(self, query: dict | None = None):
        with self._lock:
            for d in self.docs:
                if self._matches(d, query or {}):
                    return deepcopy(d)
            return None

    def find(self, query: dict | None = None):
        with self._lock:
            matched = [deepcopy(d) for d in self.docs if self._matches(d, query or {})]
            return FakeCursor(matched)

    def count_documents(self, query: dict | None = None) -> int:
        with self._lock:
            return sum(1 for d in self.docs if self._matches(d, query or {}))

    def update_one(self, query: dict, update: dict, upsert: bool = False):
        with self._lock:
            for d in self.docs:
                if self._matches(d, query):
                    self._apply_update(d, update)
                    return type('UpdateResult', (), {'matched_count': 1, 'modified_count': 1})()
            if upsert:
                new_doc = dict(query)
                if '$setOnInsert' in update:
                    new_doc.update(update['$setOnInsert'])
                self._apply_update(new_doc, update)
                new_doc.setdefault('_id', ObjectId())
                self.docs.append(new_doc)
            return type('UpdateResult', (), {'matched_count': 0, 'modified_count': 0})()

    def update_many(self, query: dict, update: dict):
        with self._lock:
            count = 0
            for d in self.docs:
                if self._matches(d, query):
                    self._apply_update(d, update)
                    count += 1
            return type('UpdateResult', (), {'matched_count': count, 'modified_count': count})()

    def find_one_and_update(self, query: dict, update: dict, return_document=None):
        from pymongo import ReturnDocument
        with self._lock:
            for d in self.docs:
                if self._matches(d, query):
                    before = deepcopy(d)
                    self._apply_update(d, update)
                    if return_document == ReturnDocument.BEFORE:
                        return before
                    return deepcopy(d)
            return None

    def find_one_and_delete(self, query: dict):
        with self._lock:
            for idx, d in enumerate(self.docs):
                if self._matches(d, query):
                    removed = self.docs.pop(idx)
                    return deepcopy(removed)
            return None

    def delete_one(self, query: dict):
        with self._lock:
            for idx, d in enumerate(self.docs):
                if self._matches(d, query):
                    self.docs.pop(idx)
                    return type('DeleteResult', (), {'deleted_count': 1})()
            return type('DeleteResult', (), {'deleted_count': 0})()

    def delete_many(self, query: dict):
        with self._lock:
            before = len(self.docs)
            self.docs = [d for d in self.docs if not self._matches(d, query)]
            return type('DeleteResult', (), {'deleted_count': before - len(self.docs)})()


class MockMongoTestCase(TestCase):
    """Base test case that patches marketplace.db.get_collection with in-memory FakeCollections."""

    def setUp(self):
        super().setUp()
        self.collections = {
            'users': FakeCollection(),
            'farmers': FakeCollection(),
            'buyers': FakeCollection(),
            'products': FakeCollection(),
            'orders': FakeCollection(),
            'enquiries': FakeCollection(),
        }
        self.patcher = patch(
            'marketplace.db.get_collection',
            side_effect=lambda name: self.collections[name],
        )
        self.patcher.start()
        self.addCleanup(self.patcher.stop)

    def create_user_with_role(self, username: str, role: str, password: str = 'pass1234'):
        is_staff = role == 'admin'
        user = User.objects.create_user(
            username=username,
            email=f'{username}@example.com',
            password=password,
            first_name=username.title(),
            is_staff=is_staff,
            is_superuser=is_staff,
        )
        profile = {
            'django_user_id': user.id,
            'username': username,
            'full_name': username.title(),
            'email': f'{username}@example.com',
            'phone': '9876543210',
            'location': 'Anand, Gujarat',
            'role': role,
            'created_at': datetime.now(timezone.utc),
        }
        self.collections['users'].insert_one(profile)
        if role == 'farmer':
            self.collections['farmers'].insert_one(profile)
        elif role == 'buyer':
            self.collections['buyers'].insert_one(profile)
        return user


class FormValidationTests(TestCase):
    def test_registration_form_password_mismatch(self):
        form = RegistrationForm(data={
            'role': 'farmer',
            'full_name': 'Test Farmer',
            'username': 'testfarmer',
            'email': 'farmer@example.com',
            'phone': '9876543210',
            'location': 'Anand',
            'password1': 'secret123',
            'password2': 'different',
        })
        self.assertFalse(form.is_valid())
        self.assertIn('password2', form.errors)

    def test_product_form_auto_out_of_stock_when_zero_quantity(self):
        form = ProductForm(data={
            'crop_name': 'Wheat',
            'category': 'Grains',
            'available_quantity': 0,
            'price_per_kg': 45,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-20',
            'location': 'Anand',
        })
        self.assertTrue(form.is_valid())
        self.assertEqual(form.cleaned_data['status'], 'Out of Stock')

    def test_order_and_enquiry_form_validation(self):
        order_form = OrderForm(data={'quantity_kg': 0, 'delivery_address': ''})
        self.assertFalse(order_form.is_valid())
        enquiry_form = EnquiryForm(data={'requested_quantity': 10, 'contact_preference': 'Phone', 'message': 'Interested'})
        self.assertTrue(enquiry_form.is_valid())


class AccessControlTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.farmer = self.create_user_with_role('farmer1', 'farmer')
        self.buyer = self.create_user_with_role('buyer1', 'buyer')
        self.admin = self.create_user_with_role('admin1', 'admin')

    def test_farmer_required_blocks_buyer(self):
        self.client.force_login(self.buyer)
        resp = self.client.get(reverse('product_create'))
        self.assertEqual(resp.status_code, 403)

    def test_admin_required_blocks_farmer(self):
        self.client.force_login(self.farmer)
        resp = self.client.get(reverse('admin_users'))
        self.assertEqual(resp.status_code, 403)

    def test_unauthenticated_redirects_to_login(self):
        resp = self.client.get(reverse('product_create'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn('/login/', resp.url)


class ProductCRUDAndSearchTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.farmer1 = self.create_user_with_role('farmer1', 'farmer')
        self.farmer2 = self.create_user_with_role('farmer2', 'farmer')
        self.buyer = self.create_user_with_role('buyer1', 'buyer')

    def test_farmer_create_edit_delete_product(self):
        self.client.force_login(self.farmer1)
        resp = self.client.post(reverse('product_create'), {
            'crop_name': 'Organic Rice',
            'category': 'Grains',
            'available_quantity': 100,
            'price_per_kg': 80,
            'quality_grade': 'Organic',
            'status': 'Available',
            'harvest_date': '2026-11-15',
            'location': 'Anand',
            'description': 'Fresh harvest',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['products'].count_documents({}), 1)
        prod = self.collections['products'].find_one({})
        prod_id = str(prod['_id'])

        # Edit
        resp = self.client.post(reverse('product_edit', args=[prod_id]), {
            'crop_name': 'Organic Basmati Rice',
            'category': 'Grains',
            'available_quantity': 120,
            'price_per_kg': 90,
            'quality_grade': 'Organic',
            'status': 'Available',
            'harvest_date': '2026-11-15',
            'location': 'Anand',
            'description': 'Updated',
        })
        self.assertEqual(resp.status_code, 302)
        updated = self.collections['products'].find_one({'_id': prod['_id']})
        self.assertEqual(updated['crop_name'], 'Organic Basmati Rice')

        # Another farmer cannot edit
        self.client.force_login(self.farmer2)
        resp = self.client.get(reverse('product_edit', args=[prod_id]))
        self.assertEqual(resp.status_code, 403)

        # Owner deletes
        self.client.force_login(self.farmer1)
        resp = self.client.post(reverse('product_delete', args=[prod_id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['products'].count_documents({}), 0)

    def test_product_search_and_filter(self):
        self.collections['products'].insert_one({
            'crop_name': 'Red Onions',
            'category': 'Vegetables',
            'available_quantity': 200.0,
            'price_per_kg': 30.0,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-20',
            'location': 'Nashik',
            'farmer_id': self.farmer1.id,
            'farmer_name': 'Farmer1',
            'created_at': datetime.now(timezone.utc),
        })
        self.collections['products'].insert_one({
            'crop_name': 'Basmati Rice',
            'category': 'Grains',
            'available_quantity': 0.0,
            'price_per_kg': 90.0,
            'quality_grade': 'Organic',
            'status': 'Out of Stock',
            'harvest_date': '2026-11-10',
            'location': 'Anand',
            'farmer_id': self.farmer1.id,
            'farmer_name': 'Farmer1',
            'created_at': datetime.now(timezone.utc),
        })
        resp = self.client.get(reverse('product_list'), {'q': 'onion', 'availability': 'available'})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'Red Onions')
        self.assertNotContains(resp, 'Basmati Rice')


class OrderAndStockTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.farmer = self.create_user_with_role('farmer1', 'farmer')
        self.buyer = self.create_user_with_role('buyer1', 'buyer')
        res = self.collections['products'].insert_one({
            'crop_name': 'Toor Dal',
            'category': 'Pulses',
            'available_quantity': 50.0,
            'price_per_kg': 100.0,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-10',
            'location': 'Anand',
            'farmer_id': self.farmer.id,
            'farmer_name': 'Farmer1',
            'created_at': datetime.now(timezone.utc),
        })
        self.prod_id = str(res.inserted_id)

    def test_order_placement_decrements_stock_and_cancel_restores(self):
        self.client.force_login(self.buyer)
        # Insufficient stock fails
        resp = self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 80,
            'delivery_address': 'Ahmedabad',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['orders'].count_documents({}), 0)

        # Valid order for full 50 kg marks Out of Stock
        resp = self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 50,
            'delivery_address': 'Ahmedabad',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['orders'].count_documents({}), 1)
        prod = self.collections['products'].find_one({})
        self.assertEqual(prod['available_quantity'], 0)
        self.assertEqual(prod['status'], 'Out of Stock')

        # Buyer cancels pending order -> stock restored
        order = self.collections['orders'].find_one({})
        resp = self.client.post(reverse('order_delete', args=[str(order['_id'])]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['orders'].count_documents({}), 0)
        prod = self.collections['products'].find_one({})
        self.assertEqual(prod['available_quantity'], 50.0)
        self.assertEqual(prod['status'], 'Available')

    def test_farmer_updates_order_status_and_reject_restores_stock(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 20,
            'delivery_address': 'Pune',
        })
        order = self.collections['orders'].find_one({})
        order_id = str(order['_id'])

        self.client.force_login(self.farmer)
        resp = self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Rejected'})
        self.assertEqual(resp.status_code, 302)
        updated_order = self.collections['orders'].find_one({'_id': order['_id']})
        self.assertEqual(updated_order['status'], 'Rejected')
        prod = self.collections['products'].find_one({})
        self.assertEqual(prod['available_quantity'], 50.0)


class EnquiryCRUDTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.farmer = self.create_user_with_role('farmer1', 'farmer')
        self.buyer = self.create_user_with_role('buyer1', 'buyer')
        res = self.collections['products'].insert_one({
            'crop_name': 'Turmeric',
            'category': 'Spices',
            'available_quantity': 40.0,
            'price_per_kg': 140.0,
            'quality_grade': 'Organic',
            'status': 'Available',
            'harvest_date': '2026-11-05',
            'location': 'Anand',
            'farmer_id': self.farmer.id,
            'farmer_name': 'Farmer1',
            'created_at': datetime.now(timezone.utc),
        })
        self.prod_id = str(res.inserted_id)

    def test_enquiry_lifecycle(self):
        self.client.force_login(self.buyer)
        resp = self.client.post(reverse('enquiry_create', args=[self.prod_id]), {
            'requested_quantity': 15,
            'contact_preference': 'Phone',
            'message': 'Is it sun-dried?',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['enquiries'].count_documents({}), 1)
        enq = self.collections['enquiries'].find_one({})
        enq_id = str(enq['_id'])

        # Farmer replies and closes
        self.client.force_login(self.farmer)
        resp = self.client.post(reverse('enquiry_reply', args=[enq_id]), {
            'status': 'Closed',
            'farmer_reply': 'Yes, 100% sun-dried.',
        })
        self.assertEqual(resp.status_code, 302)
        updated = self.collections['enquiries'].find_one({'_id': enq['_id']})
        self.assertEqual(updated['status'], 'Closed')

        # Farmer deletes closed enquiry
        resp = self.client.post(reverse('enquiry_delete', args=[enq_id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['enquiries'].count_documents({}), 0)


class DashboardTests(MockMongoTestCase):
    def test_dashboards_render_for_all_roles(self):
        for role in ('admin', 'farmer', 'buyer'):
            user = self.create_user_with_role(f'{role}_u', role)
            self.client.force_login(user)
            resp = self.client.get(reverse('dashboard'))
            self.assertEqual(resp.status_code, 200)


class DuplicateEmailAndSyncFailureTests(MockMongoTestCase):
    def test_registration_rejects_duplicate_email_case_insensitive(self):
        self.create_user_with_role('existing', 'buyer')
        resp = self.client.post(reverse('register'), {
            'role': 'farmer',
            'full_name': 'Another User',
            'username': 'newuser1',
            'email': 'EXISTING@EXAMPLE.COM',
            'phone': '9876543210',
            'location': 'Anand',
            'password1': 'secret123',
            'password2': 'secret123',
        })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='newuser1').exists())

    def test_profile_update_rejects_duplicate_email(self):
        u1 = self.create_user_with_role('userone', 'buyer')
        self.create_user_with_role('usertwo', 'farmer')
        self.client.force_login(u1)
        resp = self.client.post(reverse('profile'), {
            'full_name': 'User One',
            'email': 'usertwo@example.com',
            'phone': '9876543210',
            'location': 'Anand',
            'bio': '',
        })
        self.assertEqual(resp.status_code, 200)
        u1.refresh_from_db()
        self.assertEqual(u1.email, 'userone@example.com')

    def test_registration_rolls_back_django_user_on_mongo_failure(self):
        with patch.object(self.collections['users'], 'insert_one', side_effect=RuntimeError('Mongo down')):
            resp = self.client.post(reverse('register'), {
                'role': 'buyer',
                'full_name': 'Sync Fail User',
                'username': 'syncfail',
                'email': 'syncfail@example.com',
                'phone': '9876543210',
                'location': 'Anand',
                'password1': 'secret123',
                'password2': 'secret123',
            })
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(User.objects.filter(username='syncfail').exists())
        self.assertEqual(self.collections['buyers'].count_documents({}), 0)

    def test_profile_update_rolls_back_django_user_on_mongo_failure(self):
        buyer = self.create_user_with_role('buyer_sync', 'buyer')
        self.client.force_login(buyer)
        with patch.object(self.collections['users'], 'update_one', side_effect=RuntimeError('Mongo down')):
            resp = self.client.post(reverse('profile'), {
                'full_name': 'Changed Name',
                'email': 'changed@example.com',
                'phone': '9999999999',
                'location': 'Surat',
                'bio': 'Updated',
            })
        self.assertEqual(resp.status_code, 200)
        buyer.refresh_from_db()
        self.assertEqual(buyer.email, 'buyer_sync@example.com')
        self.assertEqual(buyer.first_name, 'Buyer_Sync')


class OrderConcurrencyTransitionAndStockSafetyTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.farmer = self.create_user_with_role('farmer1', 'farmer')
        self.farmer2 = self.create_user_with_role('farmer2', 'farmer')
        self.buyer = self.create_user_with_role('buyer1', 'buyer')
        self.buyer2 = self.create_user_with_role('buyer2', 'buyer')
        res = self.collections['products'].insert_one({
            'crop_name': 'Organic Wheat',
            'category': 'Grains',
            'available_quantity': 50.0,
            'price_per_kg': 40.0,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-10',
            'location': 'Anand',
            'farmer_id': self.farmer.id,
            'farmer_name': 'Farmer1',
            'created_at': datetime.now(timezone.utc),
            'updated_at': datetime.now(timezone.utc),
        })
        self.prod_oid = res.inserted_id
        self.prod_id = str(self.prod_oid)

    def test_order_insert_failure_restores_reserved_stock(self):
        self.client.force_login(self.buyer)
        with patch.object(self.collections['orders'], 'insert_one', side_effect=RuntimeError('Insert failed')):
            resp = self.client.post(reverse('order_create', args=[self.prod_id]), {
                'quantity_kg': 50,
                'delivery_address': 'Ahmedabad',
            })
        self.assertEqual(resp.status_code, 302)
        prod = self.collections['products'].find_one({'_id': self.prod_oid})
        self.assertEqual(prod['available_quantity'], 50.0)
        self.assertEqual(prod['status'], 'Available')
        self.assertEqual(self.collections['orders'].count_documents({}), 0)

    def test_concurrent_stock_reservation_prevents_overselling(self):
        from marketplace.views import _place_order_safely

        product = self.collections['products'].find_one({'_id': self.prod_oid})

        def place(bid):
            return _place_order_safely(
                product=product,
                buyer_id=bid,
                buyer_name=f'Buyer {bid}',
                buyer_phone='9876543210',
                qty=30.0,
                delivery_address='Ahmedabad',
            )

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(place, [self.buyer.id, self.buyer2.id]))

        successes = [r for r in results if r[0]]
        failures = [r for r in results if not r[0]]
        self.assertEqual(len(successes), 1)
        self.assertEqual(len(failures), 1)
        prod = self.collections['products'].find_one({'_id': self.prod_oid})
        self.assertEqual(prod['available_quantity'], 20.0)
        self.assertEqual(self.collections['orders'].count_documents({}), 1)

    def test_valid_and_invalid_order_status_transitions(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 10,
            'delivery_address': 'Ahmedabad',
        })
        order = self.collections['orders'].find_one({})
        order_id = str(order['_id'])

        self.client.force_login(self.farmer)
        # Invalid: Pending -> Completed directly
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Completed'})
        self.assertEqual(self.collections['orders'].find_one({'_id': order['_id']})['status'], 'Pending')

        # Valid: Pending -> Accepted
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Accepted'})
        self.assertEqual(self.collections['orders'].find_one({'_id': order['_id']})['status'], 'Accepted')

        # Invalid: Accepted -> Rejected (must not restore stock or change status)
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Rejected'})
        self.assertEqual(self.collections['orders'].find_one({'_id': order['_id']})['status'], 'Accepted')
        self.assertEqual(self.collections['products'].find_one({'_id': self.prod_oid})['available_quantity'], 40.0)

        # Valid: Accepted -> Completed
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Completed'})
        self.assertEqual(self.collections['orders'].find_one({'_id': order['_id']})['status'], 'Completed')

        # Invalid: Completed -> Pending
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Pending'})
        self.assertEqual(self.collections['orders'].find_one({'_id': order['_id']})['status'], 'Completed')

    def test_prevent_double_stock_restoration_on_repeated_reject(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 20,
            'delivery_address': 'Ahmedabad',
        })
        order = self.collections['orders'].find_one({})
        order_id = str(order['_id'])

        self.client.force_login(self.farmer)
        # First reject restores 20 kg (30 -> 50)
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Rejected'})
        self.assertEqual(self.collections['products'].find_one({'_id': self.prod_oid})['available_quantity'], 50.0)

        # Second reject must be blocked and NOT restore another 20 kg
        self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Rejected'})
        self.assertEqual(self.collections['products'].find_one({'_id': self.prod_oid})['available_quantity'], 50.0)

    def test_product_edit_prevents_overwriting_concurrent_pending_order_stock(self):
        self.client.force_login(self.farmer)
        get_resp = self.client.get(reverse('product_edit', args=[self.prod_id]))
        self.assertEqual(get_resp.status_code, 200)
        stale_ts = get_resp.context['form'].initial['expected_updated_at']

        # Buyer places an order while farmer has edit form open
        self.client.force_login(self.buyer)
        self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 15,
            'delivery_address': 'Surat',
        })
        self.assertEqual(self.collections['products'].find_one({'_id': self.prod_oid})['available_quantity'], 35.0)

        # Farmer submits stale edit form with 50.0 kg
        self.client.force_login(self.farmer)
        post_resp = self.client.post(reverse('product_edit', args=[self.prod_id]), {
            'crop_name': 'Organic Wheat',
            'category': 'Grains',
            'available_quantity': 50,
            'price_per_kg': 45,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-10',
            'location': 'Anand',
            'description': '',
            'expected_updated_at': stale_ts,
        })
        self.assertEqual(post_resp.status_code, 200)
        # Stock must remain 35.0, not overwritten to 50.0
        self.assertEqual(self.collections['products'].find_one({'_id': self.prod_oid})['available_quantity'], 35.0)

    def test_product_delete_blocked_with_active_orders(self):
        self.client.force_login(self.buyer)
        self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 10,
            'delivery_address': 'Surat',
        })
        self.client.force_login(self.farmer)
        resp = self.client.post(reverse('product_delete', args=[self.prod_id]))
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['products'].count_documents({}), 1)


class AuthorizationAndOwnershipTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.farmer1 = self.create_user_with_role('farmer1', 'farmer')
        self.farmer2 = self.create_user_with_role('farmer2', 'farmer')
        self.buyer1 = self.create_user_with_role('buyer1', 'buyer')
        self.buyer2 = self.create_user_with_role('buyer2', 'buyer')
        res = self.collections['products'].insert_one({
            'crop_name': 'Bajra',
            'category': 'Grains',
            'available_quantity': 100.0,
            'price_per_kg': 35.0,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-10',
            'location': 'Anand',
            'farmer_id': self.farmer1.id,
            'farmer_name': 'Farmer1',
            'created_at': datetime.now(timezone.utc),
            'updated_at': datetime.now(timezone.utc),
        })
        self.prod_id = str(res.inserted_id)

    def test_ownership_enforcement_on_orders_and_enquiries(self):
        self.client.force_login(self.buyer1)
        self.client.post(reverse('order_create', args=[self.prod_id]), {
            'quantity_kg': 10,
            'delivery_address': 'Ahmedabad',
        })
        self.client.post(reverse('enquiry_create', args=[self.prod_id]), {
            'requested_quantity': 20,
            'contact_preference': 'Phone',
            'message': 'Need bulk quote',
        })
        order_id = str(self.collections['orders'].find_one({})['_id'])
        enq_id = str(self.collections['enquiries'].find_one({})['_id'])

        # Another buyer cannot cancel buyer1's order or delete buyer1's enquiry
        self.client.force_login(self.buyer2)
        self.assertEqual(self.client.post(reverse('order_delete', args=[order_id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('enquiry_delete', args=[enq_id])).status_code, 403)

        # Another farmer cannot update farmer1's order or reply/delete farmer1's enquiry
        self.client.force_login(self.farmer2)
        self.assertEqual(
            self.client.post(reverse('order_update_status', args=[order_id]), {'status': 'Accepted'}).status_code,
            403,
        )
        self.assertEqual(self.client.get(reverse('enquiry_reply', args=[enq_id])).status_code, 403)
        self.assertEqual(self.client.post(reverse('enquiry_delete', args=[enq_id])).status_code, 403)

    def test_user_without_mongo_role_is_blocked(self):
        orphan = User.objects.create_user(username='orphan', email='orphan@example.com', password='pass1234')
        self.client.force_login(orphan)
        self.assertEqual(self.client.get(reverse('dashboard')).status_code, 403)
        self.assertEqual(self.client.get(reverse('order_list')).status_code, 403)
        self.assertEqual(self.client.get(reverse('enquiry_list')).status_code, 403)


class AdminCRUDTests(MockMongoTestCase):
    def setUp(self):
        super().setUp()
        self.admin = self.create_user_with_role('admin1', 'admin')
        self.client.force_login(self.admin)

    def test_admin_full_crud_for_users_products_orders_and_enquiries(self):
        # Create Farmer
        resp = self.client.post(reverse('admin_create_user'), {
            'role': 'farmer',
            'full_name': 'Kiran Patel',
            'username': 'kiran_f',
            'email': 'kiran@farm.local',
            'phone': '9876500001',
            'location': 'Rajkot',
            'bio': 'Cotton & Groundnut',
            'password1': 'secret123',
            'password2': 'secret123',
        })
        self.assertEqual(resp.status_code, 302)
        farmer_user = User.objects.get(username='kiran_f')
        self.assertEqual(self.collections['farmers'].count_documents({'django_user_id': farmer_user.id}), 1)

        # Create Buyer
        resp = self.client.post(reverse('admin_create_user'), {
            'role': 'buyer',
            'full_name': 'Meera Shah',
            'username': 'meera_b',
            'email': 'meera@buyer.local',
            'phone': '9876500002',
            'location': 'Vadodara',
            'bio': 'Retailer',
            'password1': 'secret123',
            'password2': 'secret123',
        })
        self.assertEqual(resp.status_code, 302)
        buyer_user = User.objects.get(username='meera_b')
        self.assertEqual(self.collections['buyers'].count_documents({'django_user_id': buyer_user.id}), 1)

        # Edit Farmer
        resp = self.client.post(reverse('admin_edit_user', args=[farmer_user.id]), {
            'full_name': 'Kiranbhai Patel',
            'email': 'kiran.updated@farm.local',
            'phone': '9876500099',
            'location': 'Jamnagar',
            'bio': 'Updated bio',
        })
        self.assertEqual(resp.status_code, 302)
        farmer_user.refresh_from_db()
        self.assertEqual(farmer_user.email, 'kiran.updated@farm.local')

        # Admin Create Product assigned to farmer
        resp = self.client.post(reverse('product_create'), {
            'farmer_id': str(farmer_user.id),
            'crop_name': 'Groundnut',
            'category': 'Pulses',
            'available_quantity': 100,
            'price_per_kg': 90,
            'quality_grade': 'A',
            'status': 'Available',
            'harvest_date': '2026-11-20',
            'location': 'Jamnagar',
            'description': 'Fresh harvest',
        })
        self.assertEqual(resp.status_code, 302)
        prod = self.collections['products'].find_one({})
        prod_id = str(prod['_id'])

        # Admin Create Order
        resp = self.client.post(reverse('admin_order_create'), {
            'product_id': prod_id,
            'buyer_id': str(buyer_user.id),
            'quantity_kg': 25,
            'delivery_address': 'Alkapuri, Vadodara',
            'notes': 'Morning delivery',
        })
        self.assertEqual(resp.status_code, 302)
        order = self.collections['orders'].find_one({})
        order_id = str(order['_id'])
        self.assertEqual(self.collections['products'].find_one({'_id': prod['_id']})['available_quantity'], 75.0)

        # Admin Edit Order
        resp = self.client.post(reverse('admin_order_edit', args=[order_id]), {
            'delivery_address': 'Race Course, Vadodara',
            'notes': 'Call on arrival',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(
            self.collections['orders'].find_one({'_id': order['_id']})['delivery_address'],
            'Race Course, Vadodara',
        )

        # Admin Create Enquiry
        resp = self.client.post(reverse('admin_enquiry_create'), {
            'product_id': prod_id,
            'buyer_id': str(buyer_user.id),
            'requested_quantity': 50,
            'contact_preference': 'Email',
            'message': 'Need lab report',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(self.collections['enquiries'].count_documents({}), 1)

        # Deleting farmer while active Pending order exists is blocked
        self.client.post(reverse('admin_delete_user', args=[farmer_user.id]))
        self.assertTrue(User.objects.filter(id=farmer_user.id).exists())

        # Admin deletes pending order -> stock restored to 100
        self.client.post(reverse('order_delete', args=[order_id]))
        self.assertEqual(self.collections['products'].find_one({'_id': prod['_id']})['available_quantity'], 100.0)

        # Now admin can delete farmer & buyer
        self.client.post(reverse('admin_delete_user', args=[farmer_user.id]))
        self.client.post(reverse('admin_delete_user', args=[buyer_user.id]))
        self.assertFalse(User.objects.filter(id=farmer_user.id).exists())
        self.assertFalse(User.objects.filter(id=buyer_user.id).exists())
