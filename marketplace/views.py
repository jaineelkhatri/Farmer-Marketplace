"""Views for the Rural Produce Marketplace and Farmer-to-Buyer Portal."""

from __future__ import annotations

import re
from datetime import datetime, timezone

from django.contrib import messages
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User
from django.http import Http404
from django.shortcuts import redirect, render
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST
from pymongo import DESCENDING, ReturnDocument

from .db import (
    buyers_col,
    enquiries_col,
    farmers_col,
    orders_col,
    parse_object_id,
    products_col,
    serialize_doc,
    serialize_docs,
    users_col,
)
from .decorators import admin_required, buyer_required, farmer_required, get_user_profile, get_user_role, role_required
from .forms import (
    CATEGORY_CHOICES,
    ORDER_STATUS_CHOICES,
    QUALITY_GRADE_CHOICES,
    VALID_ORDER_TRANSITIONS,
    AdminEnquiryCreateForm,
    AdminOrderCreateForm,
    AdminOrderEditForm,
    AdminProductFarmerForm,
    AdminUserCreateForm,
    AdminUserEditForm,
    EnquiryForm,
    EnquiryReplyForm,
    LoginForm,
    OrderForm,
    OrderStatusForm,
    ProductForm,
    ProfileForm,
    RegistrationForm,
)


def _now():
    return datetime.now(timezone.utc)


def _restore_product_stock(product_id, quantity_kg: float) -> None:
    """Restore product stock and mark Available when a pending/accepted order is cancelled or rejected."""
    prod_oid = parse_object_id(product_id)
    if not prod_oid or quantity_kg <= 0:
        return
    products_col().update_one(
        {'_id': prod_oid},
        {
            '$inc': {'available_quantity': quantity_kg},
            '$set': {'status': 'Available', 'updated_at': _now()},
        },
    )


def _get_product_or_404(product_id: str) -> dict:
    oid = parse_object_id(product_id)
    if not oid:
        raise Http404('Product not found.')
    doc = products_col().find_one({'_id': oid})
    if not doc:
        raise Http404('Product not found.')
    return doc


# ---------------------------------------------------------------------------
# Public & Authentication Views
# ---------------------------------------------------------------------------

def home(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    featured = serialize_docs(
        products_col().find({'status': 'Available'}).sort('created_at', DESCENDING).limit(6)
    )
    return render(request, 'marketplace/home.html', {'featured_products': featured})


def _create_user_with_mongo_sync(
    *,
    role: str,
    username: str,
    email: str,
    password: str,
    full_name: str,
    phone: str,
    location: str,
    bio: str = '',
) -> User:
    """Create a Django User and synchronized MongoDB user/role documents with rollback on failure."""
    normalized_email = email.strip().lower()
    user = User.objects.create_user(
        username=username,
        email=normalized_email,
        password=password,
        first_name=full_name,
    )
    now = _now()
    base_profile = {
        'django_user_id': user.id,
        'username': username,
        'full_name': full_name,
        'email': normalized_email,
        'phone': phone,
        'location': location,
        'role': role,
        'bio': bio,
        'created_at': now,
        'updated_at': now,
    }
    try:
        users_col().insert_one(dict(base_profile))
        role_doc = {
            'django_user_id': user.id,
            'username': username,
            'full_name': full_name,
            'email': normalized_email,
            'phone': phone,
            'location': location,
            'bio': bio,
            'created_at': now,
            'updated_at': now,
        }
        if role == 'farmer':
            farmers_col().insert_one(role_doc)
        elif role == 'buyer':
            buyers_col().insert_one(role_doc)
    except Exception:
        # Compensating rollback so Django auth and MongoDB never drift out of sync
        try:
            users_col().delete_many({'django_user_id': user.id})
            farmers_col().delete_many({'django_user_id': user.id})
            buyers_col().delete_many({'django_user_id': user.id})
        except Exception:
            pass
        user.delete()
        raise
    return user


def _place_order_safely(
    *,
    product: dict,
    buyer_id: int,
    buyer_name: str,
    buyer_phone: str,
    qty: float,
    delivery_address: str,
    notes: str = '',
) -> tuple[bool, str, object | None]:
    """Atomically reserve stock and insert order; roll back stock if order insertion fails."""
    now = _now()
    updated_product = products_col().find_one_and_update(
        {
            '_id': product['_id'],
            'status': 'Available',
            'available_quantity': {'$gte': qty},
        },
        {
            '$inc': {'available_quantity': -qty},
            '$set': {'updated_at': now},
        },
        return_document=ReturnDocument.AFTER,
    )

    if updated_product is None:
        return False, 'Insufficient stock or product is currently unavailable.', None

    if float(updated_product.get('available_quantity', 0)) <= 0:
        products_col().update_one(
            {'_id': product['_id'], 'available_quantity': {'$lte': 0}},
            {'$set': {'status': 'Out of Stock', 'available_quantity': 0.0, 'updated_at': now}},
        )

    price_per_kg = float(product.get('price_per_kg', 0))
    total_price = round(qty * price_per_kg, 2)

    try:
        res = orders_col().insert_one({
            'product_id': str(product['_id']),
            'crop_name': product.get('crop_name', ''),
            'farmer_id': product.get('farmer_id'),
            'farmer_name': product.get('farmer_name', ''),
            'buyer_id': buyer_id,
            'buyer_name': buyer_name,
            'buyer_phone': buyer_phone,
            'quantity_kg': qty,
            'price_per_kg': price_per_kg,
            'total_price': total_price,
            'delivery_address': delivery_address,
            'notes': notes,
            'status': 'Pending',
            'created_at': now,
            'updated_at': now,
        })
    except Exception:
        _restore_product_stock(product['_id'], qty)
        return False, 'Could not place order due to a database error. Stock reservation was rolled back.', None

    return True, f"Order placed for {qty} kg of {product.get('crop_name')} (₹{total_price}).", res.inserted_id


def register_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    if request.method == 'POST':
        form = RegistrationForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            email_regex = {'$regex': f"^{re.escape(data['email'])}$", '$options': 'i'}
            try:
                if users_col().find_one({'email': email_regex}):
                    form.add_error('email', 'An account with this email address already exists.')
                    return render(request, 'marketplace/register.html', {'form': form})
            except Exception:
                pass
            try:
                user = _create_user_with_mongo_sync(
                    role=data['role'],
                    username=data['username'],
                    email=data['email'],
                    password=data['password1'],
                    full_name=data['full_name'],
                    phone=data['phone'],
                    location=data['location'],
                )
            except Exception:
                messages.error(request, 'Registration failed due to a database synchronization error. Please try again.')
                return render(request, 'marketplace/register.html', {'form': form})

            login(request, user)
            messages.success(request, f"Welcome, {data['full_name']}! Your {data['role']} account is ready.")
            return redirect('dashboard')
    else:
        form = RegistrationForm()
    return render(request, 'marketplace/register.html', {'form': form})


def login_view(request):
    if request.user.is_authenticated:
        return redirect('dashboard')
    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            user = authenticate(
                request,
                username=form.cleaned_data['username'],
                password=form.cleaned_data['password'],
            )
            if user is not None:
                login(request, user)
                # Ensure admin metadata exists in MongoDB if created via createsuperuser
                if (user.is_staff or user.is_superuser) and not users_col().find_one({'django_user_id': user.id}):
                    users_col().insert_one({
                        'django_user_id': user.id,
                        'username': user.username,
                        'full_name': user.get_full_name() or user.username,
                        'email': user.email or '',
                        'phone': '',
                        'location': 'Headquarters',
                        'role': 'admin',
                        'bio': 'Portal Administrator',
                        'created_at': _now(),
                        'updated_at': _now(),
                    })
                messages.success(request, f'Signed in as {user.username}.')
                next_url = request.GET.get('next') or ''
                if next_url and url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}):
                    return redirect(next_url)
                return redirect('dashboard')
            messages.error(request, 'Invalid username or password.')
    else:
        form = LoginForm()
    return render(request, 'marketplace/login.html', {'form': form})


@require_POST
def logout_view(request):
    logout(request)
    messages.info(request, 'You have been signed out.')
    return redirect('home')


@login_required
def profile_view(request):
    role = get_user_role(request.user)
    profile = get_user_profile(request.user) or {}
    if request.method == 'POST':
        form = ProfileForm(request.POST, user=request.user)
        if form.is_valid():
            data = form.cleaned_data
            old_email = request.user.email
            old_first_name = request.user.first_name
            request.user.email = data['email']
            request.user.first_name = data['full_name']
            request.user.save(update_fields=['email', 'first_name'])

            now = _now()
            update_fields = {
                'full_name': data['full_name'],
                'email': data['email'],
                'phone': data['phone'],
                'location': data['location'],
                'bio': data.get('bio', ''),
                'updated_at': now,
            }
            try:
                users_col().update_one(
                    {'django_user_id': request.user.id},
                    {
                        '$set': update_fields,
                        '$setOnInsert': {
                            'django_user_id': request.user.id,
                            'username': request.user.username,
                            'role': role or 'buyer',
                            'created_at': now,
                        },
                    },
                    upsert=True,
                )
                if role == 'farmer':
                    farmers_col().update_one(
                        {'django_user_id': request.user.id},
                        {'$set': update_fields},
                        upsert=True,
                    )
                    products_col().update_many(
                        {'farmer_id': request.user.id},
                        {'$set': {'farmer_name': data['full_name'], 'farmer_phone': data['phone']}},
                    )
                elif role == 'buyer':
                    buyers_col().update_one(
                        {'django_user_id': request.user.id},
                        {'$set': update_fields},
                        upsert=True,
                    )
            except Exception:
                # Roll back Django User fields if MongoDB sync fails
                request.user.email = old_email
                request.user.first_name = old_first_name
                request.user.save(update_fields=['email', 'first_name'])
                messages.error(request, 'Could not update profile due to a database synchronization error.')
                return render(request, 'marketplace/profile.html', {'form': form, 'profile': profile})

            messages.success(request, 'Profile updated successfully.')
            return redirect('profile')
    else:
        form = ProfileForm(
            user=request.user,
            initial={
                'full_name': profile.get('full_name') or request.user.first_name or request.user.username,
                'email': profile.get('email') or request.user.email,
                'phone': profile.get('phone', ''),
                'location': profile.get('location', ''),
                'bio': profile.get('bio', ''),
            },
        )
    return render(request, 'marketplace/profile.html', {'form': form, 'profile': profile})


# ---------------------------------------------------------------------------
# Role-Based Dashboard
# ---------------------------------------------------------------------------

@role_required('admin', 'farmer', 'buyer')
def dashboard(request):
    role = get_user_role(request.user)
    if role == 'admin':
        context = {
            'total_available_products': products_col().count_documents({'status': 'Available'}),
            'active_listings': products_col().count_documents({}),
            'total_farmers': farmers_col().count_documents({}),
            'total_buyers': buyers_col().count_documents({}),
            'total_enquiries': enquiries_col().count_documents({}),
            'pending_orders': orders_col().count_documents({'status': 'Pending'}),
            'completed_orders': orders_col().count_documents({'status': 'Completed'}),
            'recent_orders': serialize_docs(orders_col().find().sort('created_at', DESCENDING).limit(5)),
            'recent_enquiries': serialize_docs(enquiries_col().find().sort('created_at', DESCENDING).limit(5)),
        }
        return render(request, 'marketplace/dashboard_admin.html', context)

    if role == 'farmer':
        uid = request.user.id
        my_products = list(products_col().find({'farmer_id': uid}))
        total_stock = sum(float(p.get('available_quantity', 0)) for p in my_products)
        context = {
            'my_active_listings': products_col().count_documents({'farmer_id': uid, 'status': 'Available'}),
            'my_total_listings': len(my_products),
            'total_stock_kg': round(total_stock, 2),
            'enquiries_received': enquiries_col().count_documents({'farmer_id': uid}),
            'pending_orders': orders_col().count_documents({'farmer_id': uid, 'status': 'Pending'}),
            'completed_orders': orders_col().count_documents({'farmer_id': uid, 'status': 'Completed'}),
            'recent_orders': serialize_docs(
                orders_col().find({'farmer_id': uid}).sort('created_at', DESCENDING).limit(5)
            ),
            'recent_enquiries': serialize_docs(
                enquiries_col().find({'farmer_id': uid}).sort('created_at', DESCENDING).limit(5)
            ),
        }
        return render(request, 'marketplace/dashboard_farmer.html', context)

    if role == 'buyer':
        uid = request.user.id
        context = {
            'available_products': products_col().count_documents({'status': 'Available'}),
            'my_enquiries': enquiries_col().count_documents({'buyer_id': uid}),
            'my_pending_orders': orders_col().count_documents({'buyer_id': uid, 'status': 'Pending'}),
            'my_completed_orders': orders_col().count_documents({'buyer_id': uid, 'status': 'Completed'}),
            'recent_orders': serialize_docs(
                orders_col().find({'buyer_id': uid}).sort('created_at', DESCENDING).limit(5)
            ),
            'recent_enquiries': serialize_docs(
                enquiries_col().find({'buyer_id': uid}).sort('created_at', DESCENDING).limit(5)
            ),
        }
        return render(request, 'marketplace/dashboard_buyer.html', context)

    return render(request, 'marketplace/403.html', status=403)


# ---------------------------------------------------------------------------
# Product Catalog & CRUD
# ---------------------------------------------------------------------------

def product_list(request):
    query: dict = {}
    q = request.GET.get('q', '').strip()
    category = request.GET.get('category', '').strip()
    quality_grade = request.GET.get('quality_grade', '').strip()
    min_price = request.GET.get('min_price', '').strip()
    max_price = request.GET.get('max_price', '').strip()
    availability = request.GET.get('availability', 'all').strip()
    mine = request.GET.get('mine', '').strip()

    if q:
        regex = {'$regex': re.escape(q), '$options': 'i'}
        query['$or'] = [
            {'crop_name': regex},
            {'farmer_name': regex},
            {'location': regex},
        ]
    if category:
        query['category'] = category
    if quality_grade:
        query['quality_grade'] = quality_grade
    if availability == 'available':
        query['status'] = 'Available'

    price_filter: dict = {}
    try:
        if min_price:
            price_filter['$gte'] = float(min_price)
    except ValueError:
        pass
    try:
        if max_price:
            price_filter['$lte'] = float(max_price)
    except ValueError:
        pass
    if price_filter:
        query['price_per_kg'] = price_filter

    if mine == '1' and request.user.is_authenticated:
        query['farmer_id'] = request.user.id

    products = serialize_docs(products_col().find(query).sort('created_at', DESCENDING))
    context = {
        'products': products,
        'categories': CATEGORY_CHOICES,
        'quality_grades': QUALITY_GRADE_CHOICES,
        'filters': {
            'q': q,
            'category': category,
            'quality_grade': quality_grade,
            'min_price': min_price,
            'max_price': max_price,
            'availability': availability,
            'mine': mine,
        },
    }
    return render(request, 'marketplace/product_list.html', context)


def product_detail(request, product_id: str):
    product = serialize_doc(_get_product_or_404(product_id))
    return render(
        request,
        'marketplace/product_detail.html',
        {
            'product': product,
            'order_form': OrderForm(),
            'enquiry_form': EnquiryForm(),
        },
    )


def _farmer_choices():
    farmers = list(farmers_col().find().sort('full_name', 1))
    return [
        (str(f['django_user_id']), f"{f.get('full_name', f.get('username', ''))} ({f.get('location', '')})")
        for f in farmers
        if f.get('django_user_id') is not None
    ]


def _buyer_choices():
    buyers = list(buyers_col().find().sort('full_name', 1))
    return [
        (str(b['django_user_id']), f"{b.get('full_name', b.get('username', ''))} ({b.get('location', '')})")
        for b in buyers
        if b.get('django_user_id') is not None
    ]


def _product_choices():
    prods = list(products_col().find().sort('crop_name', 1))
    return [
        (str(p['_id']), f"{p.get('crop_name', '')} — {p.get('farmer_name', '')} ({p.get('available_quantity', 0)} kg @ ₹{p.get('price_per_kg', 0)}/kg)")
        for p in prods
    ]


@role_required('farmer', 'admin')
def product_create(request):
    role = get_user_role(request.user)
    profile = get_user_profile(request.user) or {}

    if role == 'admin':
        farmer_choices = _farmer_choices()
        if not farmer_choices:
            messages.error(request, 'Please create or register at least one farmer before adding a product.')
            return redirect('admin_create_user')
        if request.method == 'POST':
            form = AdminProductFarmerForm(request.POST, farmer_choices=farmer_choices)
        else:
            form = AdminProductFarmerForm(
                farmer_choices=farmer_choices,
                initial={'status': 'Available'},
            )
    else:
        if request.method == 'POST':
            form = ProductForm(request.POST)
        else:
            form = ProductForm(initial={'location': profile.get('location', ''), 'status': 'Available'})

    if request.method == 'POST' and form.is_valid():
        data = form.cleaned_data
        now = _now()
        if role == 'admin':
            target_farmer_id = int(data['farmer_id'])
            farmer_doc = farmers_col().find_one({'django_user_id': target_farmer_id}) or {}
            farmer_name = farmer_doc.get('full_name') or farmer_doc.get('username') or 'Farmer'
            farmer_phone = farmer_doc.get('phone', '')
        else:
            target_farmer_id = request.user.id
            farmer_name = profile.get('full_name') or request.user.first_name or request.user.username
            farmer_phone = profile.get('phone', '')

        products_col().insert_one({
            'crop_name': data['crop_name'],
            'category': data['category'],
            'available_quantity': float(data['available_quantity']),
            'price_per_kg': float(data['price_per_kg']),
            'quality_grade': data['quality_grade'],
            'status': data['status'],
            'harvest_date': data['harvest_date'].isoformat(),
            'location': data['location'],
            'description': data.get('description', ''),
            'farmer_id': target_farmer_id,
            'farmer_name': farmer_name,
            'farmer_phone': farmer_phone,
            'created_at': now,
            'updated_at': now,
        })
        messages.success(request, f"Listing '{data['crop_name']}' added successfully.")
        return redirect('product_list')

    return render(request, 'marketplace/product_form.html', {'form': form, 'is_edit': False})


def _format_ts(ts) -> str:
    if ts is None:
        return ''
    if hasattr(ts, 'isoformat'):
        return ts.isoformat()
    return str(ts)


@role_required('farmer', 'admin')
def product_edit(request, product_id: str):
    doc = _get_product_or_404(product_id)
    role = get_user_role(request.user)
    if role == 'farmer' and doc.get('farmer_id') != request.user.id:
        return render(request, 'marketplace/403.html', status=403)

    pending_orders = list(orders_col().find({'product_id': str(doc['_id']), 'status': 'Pending'}))
    pending_reserved_qty = round(sum(float(o.get('quantity_kg', 0)) for o in pending_orders), 2)
    current_updated_at = _format_ts(doc.get('updated_at'))

    if request.method == 'POST':
        form = ProductForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            expected_ts = (data.get('expected_updated_at') or '').strip()
            if expected_ts and expected_ts != current_updated_at:
                messages.warning(
                    request,
                    'Product stock was updated by a recent order while you were editing. '
                    'Please review the latest available quantity before saving.',
                )
                fresh_form = ProductForm(
                    initial={
                        'crop_name': doc.get('crop_name'),
                        'category': doc.get('category'),
                        'available_quantity': doc.get('available_quantity'),
                        'price_per_kg': doc.get('price_per_kg'),
                        'quality_grade': doc.get('quality_grade'),
                        'status': doc.get('status'),
                        'harvest_date': doc.get('harvest_date'),
                        'location': doc.get('location'),
                        'description': doc.get('description', ''),
                        'expected_updated_at': current_updated_at,
                    }
                )
                return render(
                    request,
                    'marketplace/product_form.html',
                    {
                        'form': fresh_form,
                        'is_edit': True,
                        'product': serialize_doc(doc),
                        'pending_reserved_qty': pending_reserved_qty,
                    },
                )

            query = {'_id': doc['_id']}
            if expected_ts:
                query['updated_at'] = doc.get('updated_at')

            updated = products_col().find_one_and_update(
                query,
                {
                    '$set': {
                        'crop_name': data['crop_name'],
                        'category': data['category'],
                        'available_quantity': float(data['available_quantity']),
                        'price_per_kg': float(data['price_per_kg']),
                        'quality_grade': data['quality_grade'],
                        'status': data['status'],
                        'harvest_date': data['harvest_date'].isoformat(),
                        'location': data['location'],
                        'description': data.get('description', ''),
                        'updated_at': _now(),
                    }
                },
                return_document=ReturnDocument.AFTER,
            )
            if updated is None:
                messages.warning(
                    request,
                    'Product was modified concurrently by another action. Please review and try again.',
                )
                return redirect('product_edit', product_id=product_id)

            messages.success(request, f"Listing '{data['crop_name']}' updated.")
            return redirect('product_detail', product_id=product_id)
    else:
        form = ProductForm(
            initial={
                'crop_name': doc.get('crop_name'),
                'category': doc.get('category'),
                'available_quantity': doc.get('available_quantity'),
                'price_per_kg': doc.get('price_per_kg'),
                'quality_grade': doc.get('quality_grade'),
                'status': doc.get('status'),
                'harvest_date': doc.get('harvest_date'),
                'location': doc.get('location'),
                'description': doc.get('description', ''),
                'expected_updated_at': current_updated_at,
            }
        )
    return render(
        request,
        'marketplace/product_form.html',
        {
            'form': form,
            'is_edit': True,
            'product': serialize_doc(doc),
            'pending_reserved_qty': pending_reserved_qty,
        },
    )


@role_required('farmer', 'admin')
@require_POST
def product_delete(request, product_id: str):
    doc = _get_product_or_404(product_id)
    role = get_user_role(request.user)
    if role == 'farmer' and doc.get('farmer_id') != request.user.id:
        return render(request, 'marketplace/403.html', status=403)

    active_orders = orders_col().count_documents({
        'product_id': str(doc['_id']),
        'status': {'$in': ['Pending', 'Accepted']},
    })
    if active_orders > 0:
        messages.error(
            request,
            'Cannot delete this listing while it has Pending or Accepted orders.',
        )
        return redirect('product_detail', product_id=product_id)

    products_col().delete_one({'_id': doc['_id']})
    messages.success(request, f"Listing '{doc.get('crop_name', 'Product')}' deleted.")
    return redirect('product_list')


# ---------------------------------------------------------------------------
# Enquiries CRUD
# ---------------------------------------------------------------------------

@role_required('admin', 'farmer', 'buyer')
def enquiry_list(request):
    role = get_user_role(request.user)
    if role == 'admin':
        query = {}
    elif role == 'farmer':
        query = {'farmer_id': request.user.id}
    else:
        query = {'buyer_id': request.user.id}

    enquiries = serialize_docs(enquiries_col().find(query).sort('created_at', DESCENDING))
    return render(request, 'marketplace/enquiry_list.html', {'enquiries': enquiries})


@buyer_required
@require_POST
def enquiry_create(request, product_id: str):
    product = _get_product_or_404(product_id)
    form = EnquiryForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        profile = get_user_profile(request.user) or {}
        now = _now()
        enquiries_col().insert_one({
            'product_id': str(product['_id']),
            'crop_name': product.get('crop_name', ''),
            'farmer_id': product.get('farmer_id'),
            'farmer_name': product.get('farmer_name', ''),
            'buyer_id': request.user.id,
            'buyer_name': profile.get('full_name') or request.user.first_name or request.user.username,
            'buyer_phone': profile.get('phone', ''),
            'buyer_email': profile.get('email') or request.user.email,
            'requested_quantity': float(data['requested_quantity']),
            'contact_preference': data['contact_preference'],
            'message': data['message'],
            'status': 'Open',
            'farmer_reply': '',
            'created_at': now,
            'updated_at': now,
        })
        messages.success(request, 'Your enquiry has been sent to the farmer.')
        return redirect('enquiry_list')

    messages.error(request, 'Please correct the errors in your enquiry.')
    return render(
        request,
        'marketplace/product_detail.html',
        {
            'product': serialize_doc(product),
            'order_form': OrderForm(),
            'enquiry_form': form,
        },
    )


@role_required('farmer', 'admin')
def enquiry_reply(request, enquiry_id: str):
    oid = parse_object_id(enquiry_id)
    if not oid:
        raise Http404('Enquiry not found.')
    doc = enquiries_col().find_one({'_id': oid})
    if not doc:
        raise Http404('Enquiry not found.')

    role = get_user_role(request.user)
    if role == 'farmer' and doc.get('farmer_id') != request.user.id:
        return render(request, 'marketplace/403.html', status=403)

    if request.method == 'POST':
        form = EnquiryReplyForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            enquiries_col().update_one(
                {'_id': oid},
                {
                    '$set': {
                        'status': data['status'],
                        'farmer_reply': data.get('farmer_reply', ''),
                        'updated_at': _now(),
                    }
                },
            )
            messages.success(request, 'Enquiry updated.')
            return redirect('enquiry_list')
    else:
        form = EnquiryReplyForm(
            initial={'status': doc.get('status', 'Open'), 'farmer_reply': doc.get('farmer_reply', '')}
        )
    return render(
        request,
        'marketplace/enquiry_reply.html',
        {'form': form, 'enquiry': serialize_doc(doc)},
    )


@role_required('admin', 'farmer', 'buyer')
@require_POST
def enquiry_delete(request, enquiry_id: str):
    oid = parse_object_id(enquiry_id)
    if not oid:
        raise Http404('Enquiry not found.')
    doc = enquiries_col().find_one({'_id': oid})
    if not doc:
        raise Http404('Enquiry not found.')

    role = get_user_role(request.user)
    if role == 'buyer':
        if doc.get('buyer_id') != request.user.id:
            return render(request, 'marketplace/403.html', status=403)
    elif role == 'farmer':
        if doc.get('farmer_id') != request.user.id:
            return render(request, 'marketplace/403.html', status=403)
        if doc.get('status') != 'Closed':
            messages.error(request, 'Farmers can only delete Closed enquiries.')
            return redirect('enquiry_list')
    elif role != 'admin':
        return render(request, 'marketplace/403.html', status=403)

    enquiries_col().delete_one({'_id': oid})
    messages.success(request, 'Enquiry deleted.')
    return redirect('enquiry_list')


# ---------------------------------------------------------------------------
# Orders CRUD & Atomic Stock Management
# ---------------------------------------------------------------------------

@role_required('admin', 'farmer', 'buyer')
def order_list(request):
    role = get_user_role(request.user)
    if role == 'admin':
        query = {}
    elif role == 'farmer':
        query = {'farmer_id': request.user.id}
    else:
        query = {'buyer_id': request.user.id}

    orders = serialize_docs(orders_col().find(query).sort('created_at', DESCENDING))
    for o in orders:
        o['allowed_next_statuses'] = VALID_ORDER_TRANSITIONS.get(o.get('status'), [])
    return render(
        request,
        'marketplace/order_list.html',
        {'orders': orders, 'status_choices': ORDER_STATUS_CHOICES},
    )


@buyer_required
@require_POST
def order_create(request, product_id: str):
    product = _get_product_or_404(product_id)
    form = OrderForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Please provide a valid quantity and delivery address.')
        return render(
            request,
            'marketplace/product_detail.html',
            {
                'product': serialize_doc(product),
                'order_form': form,
                'enquiry_form': EnquiryForm(),
            },
        )

    qty = float(form.cleaned_data['quantity_kg'])
    profile = get_user_profile(request.user) or {}
    buyer_name = profile.get('full_name') or request.user.first_name or request.user.username
    buyer_phone = profile.get('phone', '')

    ok, msg, _ = _place_order_safely(
        product=product,
        buyer_id=request.user.id,
        buyer_name=buyer_name,
        buyer_phone=buyer_phone,
        qty=qty,
        delivery_address=form.cleaned_data['delivery_address'],
        notes=form.cleaned_data.get('notes', ''),
    )
    if not ok:
        messages.error(request, msg)
        return redirect('product_detail', product_id=product_id)

    messages.success(request, msg)
    return redirect('order_list')


@role_required('farmer', 'admin')
@require_POST
def order_update_status(request, order_id: str):
    oid = parse_object_id(order_id)
    if not oid:
        raise Http404('Order not found.')
    order = orders_col().find_one({'_id': oid})
    if not order:
        raise Http404('Order not found.')

    role = get_user_role(request.user)
    if role == 'farmer' and order.get('farmer_id') != request.user.id:
        return render(request, 'marketplace/403.html', status=403)

    form = OrderStatusForm(request.POST)
    if not form.is_valid():
        messages.error(request, 'Invalid order status.')
        return redirect('order_list')

    new_status = form.cleaned_data['status']
    old_status = order.get('status')

    allowed_next = VALID_ORDER_TRANSITIONS.get(old_status, [])
    if new_status not in allowed_next:
        messages.error(
            request,
            f"Invalid order status transition from '{old_status}' to '{new_status}'.",
        )
        return redirect('order_list')

    updated_order = orders_col().find_one_and_update(
        {'_id': oid, 'status': old_status},
        {'$set': {'status': new_status, 'updated_at': _now()}},
        return_document=ReturnDocument.BEFORE,
    )
    if updated_order is None:
        messages.error(request, 'Order status was already updated by another request.')
        return redirect('order_list')

    if new_status == 'Rejected':
        _restore_product_stock(
            updated_order.get('product_id'),
            float(updated_order.get('quantity_kg', 0)),
        )

    messages.success(request, f'Order status updated to {new_status}.')
    return redirect('order_list')


@role_required('admin', 'farmer', 'buyer')
@require_POST
def order_delete(request, order_id: str):
    oid = parse_object_id(order_id)
    if not oid:
        raise Http404('Order not found.')
    order = orders_col().find_one({'_id': oid})
    if not order:
        raise Http404('Order not found.')

    role = get_user_role(request.user)
    status = order.get('status')

    if role == 'buyer':
        if order.get('buyer_id') != request.user.id:
            return render(request, 'marketplace/403.html', status=403)
        if status != 'Pending':
            messages.error(request, 'Buyers can only cancel Pending orders.')
            return redirect('order_list')
        deleted_order = orders_col().find_one_and_delete(
            {'_id': oid, 'buyer_id': request.user.id, 'status': 'Pending'}
        )
        if deleted_order is None:
            messages.error(request, 'Order could not be cancelled because its status already changed.')
            return redirect('order_list')
        _restore_product_stock(deleted_order.get('product_id'), float(deleted_order.get('quantity_kg', 0)))
    elif role == 'farmer':
        if order.get('farmer_id') != request.user.id:
            return render(request, 'marketplace/403.html', status=403)
        if status not in ('Completed', 'Rejected'):
            messages.error(request, 'Farmers can only delete Completed or Rejected orders.')
            return redirect('order_list')
        deleted_order = orders_col().find_one_and_delete(
            {'_id': oid, 'farmer_id': request.user.id, 'status': {'$in': ['Completed', 'Rejected']}}
        )
        if deleted_order is None:
            messages.error(request, 'Order was already deleted or updated.')
            return redirect('order_list')
    elif role == 'admin':
        deleted_order = orders_col().find_one_and_delete({'_id': oid})
        if deleted_order is None:
            messages.error(request, 'Order was already deleted.')
            return redirect('order_list')
        if deleted_order.get('status') in ('Pending', 'Accepted'):
            _restore_product_stock(
                deleted_order.get('product_id'),
                float(deleted_order.get('quantity_kg', 0)),
            )
    else:
        return render(request, 'marketplace/403.html', status=403)

    messages.success(request, 'Order removed.')
    return redirect('order_list')


# ---------------------------------------------------------------------------
# Administrator CRUD Management (Users, Orders, Enquiries)
# ---------------------------------------------------------------------------

@admin_required
def admin_users(request):
    farmers = serialize_docs(farmers_col().find().sort('created_at', DESCENDING))
    buyers = serialize_docs(buyers_col().find().sort('created_at', DESCENDING))
    return render(request, 'marketplace/admin_users.html', {'farmers': farmers, 'buyers': buyers})


@admin_required
def admin_create_user(request):
    if request.method == 'POST':
        form = AdminUserCreateForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            try:
                _create_user_with_mongo_sync(
                    role=data['role'],
                    username=data['username'],
                    email=data['email'],
                    password=data['password1'],
                    full_name=data['full_name'],
                    phone=data['phone'],
                    location=data['location'],
                    bio=data.get('bio', ''),
                )
            except Exception:
                messages.error(request, 'Failed to create user due to a database synchronization error.')
                return render(request, 'marketplace/admin_user_form.html', {'form': form, 'is_edit': False})

            messages.success(request, f"{data['role'].title()} account '{data['username']}' created.")
            return redirect('admin_users')
    else:
        form = AdminUserCreateForm()
    return render(request, 'marketplace/admin_user_form.html', {'form': form, 'is_edit': False})


@admin_required
def admin_edit_user(request, django_user_id: int):
    target_user = User.objects.filter(id=django_user_id).first()
    mongo_user = users_col().find_one({'django_user_id': django_user_id})
    if not target_user and not mongo_user:
        raise Http404('User not found.')

    role = (mongo_user or {}).get('role')
    if role not in ('farmer', 'buyer'):
        if farmers_col().find_one({'django_user_id': django_user_id}):
            role = 'farmer'
        elif buyers_col().find_one({'django_user_id': django_user_id}):
            role = 'buyer'

    role_doc = (
        farmers_col().find_one({'django_user_id': django_user_id})
        if role == 'farmer'
        else buyers_col().find_one({'django_user_id': django_user_id})
    ) or {}
    source = mongo_user or role_doc

    if request.method == 'POST':
        form = AdminUserEditForm(request.POST, user=target_user)
        if form.is_valid():
            data = form.cleaned_data
            old_email = target_user.email if target_user else ''
            old_first_name = target_user.first_name if target_user else ''
            if target_user:
                target_user.email = data['email']
                target_user.first_name = data['full_name']
                target_user.save(update_fields=['email', 'first_name'])

            now = _now()
            update_fields = {
                'full_name': data['full_name'],
                'email': data['email'],
                'phone': data['phone'],
                'location': data['location'],
                'bio': data.get('bio', ''),
                'updated_at': now,
            }
            try:
                users_col().update_one(
                    {'django_user_id': django_user_id},
                    {'$set': update_fields},
                )
                if role == 'farmer':
                    farmers_col().update_one(
                        {'django_user_id': django_user_id},
                        {'$set': update_fields},
                        upsert=True,
                    )
                    products_col().update_many(
                        {'farmer_id': django_user_id},
                        {'$set': {'farmer_name': data['full_name'], 'farmer_phone': data['phone']}},
                    )
                elif role == 'buyer':
                    buyers_col().update_one(
                        {'django_user_id': django_user_id},
                        {'$set': update_fields},
                        upsert=True,
                    )
            except Exception:
                if target_user:
                    target_user.email = old_email
                    target_user.first_name = old_first_name
                    target_user.save(update_fields=['email', 'first_name'])
                messages.error(request, 'Failed to update user due to a database synchronization error.')
                return render(
                    request,
                    'marketplace/admin_user_form.html',
                    {'form': form, 'is_edit': True, 'target_role': role, 'target_username': source.get('username', '')},
                )

            messages.success(request, 'User account updated.')
            return redirect('admin_users')
    else:
        form = AdminUserEditForm(
            user=target_user,
            initial={
                'full_name': source.get('full_name') or (target_user.first_name if target_user else ''),
                'email': source.get('email') or (target_user.email if target_user else ''),
                'phone': source.get('phone', ''),
                'location': source.get('location', ''),
                'bio': source.get('bio', ''),
            },
        )
    return render(
        request,
        'marketplace/admin_user_form.html',
        {
            'form': form,
            'is_edit': True,
            'target_role': role,
            'target_username': source.get('username') or (target_user.username if target_user else ''),
        },
    )


@admin_required
@require_POST
def admin_delete_user(request, django_user_id: int):
    if django_user_id == request.user.id:
        messages.error(request, 'You cannot delete your own administrator account.')
        return redirect('admin_users')
    active_orders = orders_col().count_documents({
        '$or': [{'farmer_id': django_user_id}, {'buyer_id': django_user_id}],
        'status': {'$in': ['Pending', 'Accepted']},
    })
    if active_orders > 0:
        messages.error(
            request,
            'Cannot delete this user while they have Pending or Accepted orders.',
        )
        return redirect('admin_users')
    try:
        users_col().delete_many({'django_user_id': django_user_id})
        farmers_col().delete_many({'django_user_id': django_user_id})
        buyers_col().delete_many({'django_user_id': django_user_id})
        User.objects.filter(id=django_user_id).delete()
    except Exception:
        messages.error(request, 'Failed to delete user due to a database synchronization error.')
        return redirect('admin_users')
    messages.success(request, 'User account deleted from Django and MongoDB.')
    return redirect('admin_users')


@admin_required
def admin_order_create(request):
    product_choices = _product_choices()
    buyer_choices = _buyer_choices()
    if not product_choices or not buyer_choices:
        messages.error(request, 'At least one product and one buyer are required to create an order.')
        return redirect('order_list')

    if request.method == 'POST':
        form = AdminOrderCreateForm(
            request.POST,
            product_choices=product_choices,
            buyer_choices=buyer_choices,
        )
        if form.is_valid():
            data = form.cleaned_data
            product = _get_product_or_404(data['product_id'])
            buyer_id = int(data['buyer_id'])
            buyer_doc = buyers_col().find_one({'django_user_id': buyer_id}) or {}
            buyer_name = buyer_doc.get('full_name') or buyer_doc.get('username') or 'Buyer'
            buyer_phone = buyer_doc.get('phone', '')
            ok, msg, _ = _place_order_safely(
                product=product,
                buyer_id=buyer_id,
                buyer_name=buyer_name,
                buyer_phone=buyer_phone,
                qty=float(data['quantity_kg']),
                delivery_address=data['delivery_address'],
                notes=data.get('notes', ''),
            )
            if ok:
                messages.success(request, msg)
                return redirect('order_list')
            messages.error(request, msg)
    else:
        form = AdminOrderCreateForm(product_choices=product_choices, buyer_choices=buyer_choices)
    return render(request, 'marketplace/admin_order_form.html', {'form': form, 'is_edit': False})


@admin_required
def admin_order_edit(request, order_id: str):
    oid = parse_object_id(order_id)
    if not oid:
        raise Http404('Order not found.')
    order = orders_col().find_one({'_id': oid})
    if not order:
        raise Http404('Order not found.')

    if request.method == 'POST':
        form = AdminOrderEditForm(request.POST)
        if form.is_valid():
            data = form.cleaned_data
            orders_col().update_one(
                {'_id': oid},
                {
                    '$set': {
                        'delivery_address': data['delivery_address'],
                        'notes': data.get('notes', ''),
                        'updated_at': _now(),
                    }
                },
            )
            messages.success(request, 'Order details updated.')
            return redirect('order_list')
    else:
        form = AdminOrderEditForm(
            initial={
                'delivery_address': order.get('delivery_address', ''),
                'notes': order.get('notes', ''),
            }
        )
    return render(
        request,
        'marketplace/admin_order_form.html',
        {'form': form, 'is_edit': True, 'order': serialize_doc(order)},
    )


@admin_required
def admin_enquiry_create(request):
    product_choices = _product_choices()
    buyer_choices = _buyer_choices()
    if not product_choices or not buyer_choices:
        messages.error(request, 'At least one product and one buyer are required to create an enquiry.')
        return redirect('enquiry_list')

    if request.method == 'POST':
        form = AdminEnquiryCreateForm(
            request.POST,
            product_choices=product_choices,
            buyer_choices=buyer_choices,
        )
        if form.is_valid():
            data = form.cleaned_data
            product = _get_product_or_404(data['product_id'])
            buyer_id = int(data['buyer_id'])
            buyer_doc = buyers_col().find_one({'django_user_id': buyer_id}) or {}
            now = _now()
            enquiries_col().insert_one({
                'product_id': str(product['_id']),
                'crop_name': product.get('crop_name', ''),
                'farmer_id': product.get('farmer_id'),
                'farmer_name': product.get('farmer_name', ''),
                'buyer_id': buyer_id,
                'buyer_name': buyer_doc.get('full_name') or buyer_doc.get('username') or 'Buyer',
                'buyer_phone': buyer_doc.get('phone', ''),
                'buyer_email': buyer_doc.get('email', ''),
                'requested_quantity': float(data['requested_quantity']),
                'contact_preference': data['contact_preference'],
                'message': data['message'],
                'status': 'Open',
                'farmer_reply': '',
                'created_at': now,
                'updated_at': now,
            })
            messages.success(request, 'Enquiry created.')
            return redirect('enquiry_list')
    else:
        form = AdminEnquiryCreateForm(product_choices=product_choices, buyer_choices=buyer_choices)
    return render(request, 'marketplace/admin_enquiry_form.html', {'form': form})
