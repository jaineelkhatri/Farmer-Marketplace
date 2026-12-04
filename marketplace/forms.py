"""Forms and domain choices for the Rural Produce Marketplace."""

from django import forms
from django.contrib.auth.models import User

ROLE_CHOICES = [
    ('farmer', 'Farmer'),
    ('buyer', 'Buyer'),
]

CATEGORY_CHOICES = [
    ('Grains', 'Grains'),
    ('Vegetables', 'Vegetables'),
    ('Fruits', 'Fruits'),
    ('Pulses', 'Pulses'),
    ('Spices', 'Spices'),
    ('Dairy', 'Dairy'),
    ('Other', 'Other'),
]

QUALITY_GRADE_CHOICES = [
    ('A', 'Grade A'),
    ('B', 'Grade B'),
    ('C', 'Grade C'),
    ('Organic', 'Organic'),
    ('Standard', 'Standard'),
]

AVAILABILITY_CHOICES = [
    ('Available', 'Available'),
    ('Out of Stock', 'Out of Stock'),
]

CONTACT_PREF_CHOICES = [
    ('Phone', 'Phone'),
    ('Email', 'Email'),
    ('Either', 'Either'),
]

ENQUIRY_STATUS_CHOICES = [
    ('Open', 'Open'),
    ('Replied', 'Replied'),
    ('Closed', 'Closed'),
]

ORDER_STATUS_CHOICES = [
    ('Pending', 'Pending'),
    ('Accepted', 'Accepted'),
    ('Completed', 'Completed'),
    ('Rejected', 'Rejected'),
]

VALID_ORDER_TRANSITIONS = {
    'Pending': ['Accepted', 'Rejected'],
    'Accepted': ['Completed'],
    'Completed': [],
    'Rejected': [],
}


class RegistrationForm(forms.Form):
    role = forms.ChoiceField(choices=ROLE_CHOICES, widget=forms.Select(attrs={'class': 'form-control'}))
    full_name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Enter your full name'}),
    )
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Choose a username'}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'class': 'form-control', 'placeholder': 'you@example.com'}),
    )
    phone = forms.CharField(
        max_length=20,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': '+91 98765 43210'}),
    )
    location = forms.CharField(
        max_length=150,
        label='Village / District / Location',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Anand, Gujarat'}),
    )
    password1 = forms.CharField(
        label='Password',
        min_length=6,
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Minimum 6 characters'}),
    )
    password2 = forms.CharField(
        label='Confirm Password',
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Re-enter password'}),
    )

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('This username is already taken.')
        return username

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('An account with this email address already exists.')
        return email

    def clean(self):
        cleaned = super().clean()
        p1 = cleaned.get('password1')
        p2 = cleaned.get('password2')
        if p1 and p2 and p1 != p2:
            self.add_error('password2', 'Passwords do not match.')
        return cleaned


class LoginForm(forms.Form):
    username = forms.CharField(
        max_length=150,
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Username'}),
    )
    password = forms.CharField(
        widget=forms.PasswordInput(attrs={'class': 'form-control', 'placeholder': 'Password'}),
    )


class ProfileForm(forms.Form):
    full_name = forms.CharField(
        max_length=120,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    email = forms.EmailField(
        widget=forms.EmailInput(attrs={'class': 'form-control'}),
    )
    phone = forms.CharField(
        max_length=20,
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    location = forms.CharField(
        max_length=150,
        label='Village / District / Location',
        widget=forms.TextInput(attrs={'class': 'form-control'}),
    )
    bio = forms.CharField(
        required=False,
        label='Farm / Business Details',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Optional details...'}),
    )

    def __init__(self, *args, user=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.user = user

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()
        qs = User.objects.filter(email__iexact=email)
        if self.user is not None and self.user.pk:
            qs = qs.exclude(pk=self.user.pk)
        if qs.exists():
            raise forms.ValidationError('Another account with this email address already exists.')
        return email


class ProductForm(forms.Form):
    crop_name = forms.CharField(
        max_length=120,
        label='Crop / Product Name',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'e.g., Organic Basmati Rice'}),
    )
    category = forms.ChoiceField(
        choices=CATEGORY_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    available_quantity = forms.FloatField(
        min_value=0,
        label='Available Quantity (kg)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': '0'}),
    )
    price_per_kg = forms.FloatField(
        min_value=0.01,
        label='Price per kg (₹)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': '0.01'}),
    )
    quality_grade = forms.ChoiceField(
        choices=QUALITY_GRADE_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    status = forms.ChoiceField(
        choices=AVAILABILITY_CHOICES,
        required=False,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    harvest_date = forms.DateField(
        widget=forms.DateInput(attrs={'class': 'form-control', 'type': 'date'}),
    )
    location = forms.CharField(
        max_length=150,
        label='Harvest Location',
        widget=forms.TextInput(attrs={'class': 'form-control', 'placeholder': 'Village / District'}),
    )
    description = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Freshness, packaging, or delivery notes...'}),
    )
    expected_updated_at = forms.CharField(
        required=False,
        widget=forms.HiddenInput(),
    )

    def clean(self):
        cleaned = super().clean()
        qty = cleaned.get('available_quantity')
        if qty is not None and qty <= 0:
            cleaned['status'] = 'Out of Stock'
        elif not cleaned.get('status'):
            cleaned['status'] = 'Available'
        return cleaned


class EnquiryForm(forms.Form):
    requested_quantity = forms.FloatField(
        min_value=0.1,
        label='Requested Quantity (kg)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': '0.1'}),
    )
    contact_preference = forms.ChoiceField(
        choices=CONTACT_PREF_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    message = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Ask about bulk pricing, transport, or quality...'}),
    )


class EnquiryReplyForm(forms.Form):
    status = forms.ChoiceField(
        choices=ENQUIRY_STATUS_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    farmer_reply = forms.CharField(
        required=False,
        label='Reply Message',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3, 'placeholder': 'Write a response to the buyer...'}),
    )


class OrderForm(forms.Form):
    quantity_kg = forms.FloatField(
        min_value=0.1,
        label='Quantity (kg)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': '0.1'}),
    )
    delivery_address = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Full delivery address...'}),
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional delivery or packaging notes...'}),
    )


class OrderStatusForm(forms.Form):
    status = forms.ChoiceField(
        choices=ORDER_STATUS_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )


class AdminUserCreateForm(RegistrationForm):
    bio = forms.CharField(
        required=False,
        label='Farm / Business Details',
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional details...'}),
    )


class AdminUserEditForm(ProfileForm):
    pass


class AdminProductFarmerForm(ProductForm):
    farmer_id = forms.ChoiceField(
        label='Assign to Farmer',
        choices=(),
        widget=forms.Select(attrs={'class': 'form-control'}),
    )

    def __init__(self, *args, farmer_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['farmer_id'].choices = farmer_choices or []
        self.order_fields([
            'farmer_id', 'crop_name', 'category', 'available_quantity',
            'price_per_kg', 'quality_grade', 'status', 'harvest_date',
            'location', 'description', 'expected_updated_at',
        ])


class AdminOrderCreateForm(forms.Form):
    product_id = forms.ChoiceField(
        label='Product',
        choices=(),
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    buyer_id = forms.ChoiceField(
        label='Buyer',
        choices=(),
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    quantity_kg = forms.FloatField(
        min_value=0.1,
        label='Quantity (kg)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': '0.1'}),
    )
    delivery_address = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Full delivery address...'}),
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2, 'placeholder': 'Optional delivery notes...'}),
    )

    def __init__(self, *args, product_choices=None, buyer_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product_id'].choices = product_choices or []
        self.fields['buyer_id'].choices = buyer_choices or []


class AdminOrderEditForm(forms.Form):
    delivery_address = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )
    notes = forms.CharField(
        required=False,
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 2}),
    )


class AdminEnquiryCreateForm(forms.Form):
    product_id = forms.ChoiceField(
        label='Product',
        choices=(),
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    buyer_id = forms.ChoiceField(
        label='Buyer',
        choices=(),
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    requested_quantity = forms.FloatField(
        min_value=0.1,
        label='Requested Quantity (kg)',
        widget=forms.NumberInput(attrs={'class': 'form-control', 'step': '0.5', 'min': '0.1'}),
    )
    contact_preference = forms.ChoiceField(
        choices=CONTACT_PREF_CHOICES,
        widget=forms.Select(attrs={'class': 'form-control'}),
    )
    message = forms.CharField(
        widget=forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
    )

    def __init__(self, *args, product_choices=None, buyer_choices=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['product_id'].choices = product_choices or []
        self.fields['buyer_id'].choices = buyer_choices or []
