from sqlalchemy import event, Column, String, Integer, Float, Boolean, DateTime, Text, ForeignKey, JSON, Enum, UniqueConstraint, Index, CheckConstraint, text
from sqlalchemy.orm import relationship
from sqlalchemy.sql import func
import uuid
from .connection import Base
import enum


class UserRole(str, enum.Enum):
    farmer = 'farmer'
    driver = 'driver'
    expert = 'expert'
    admin = 'admin'


class VerificationStatus(str, enum.Enum):
    pending = 'pending'
    verified = 'verified'
    rejected = 'rejected'
    suspended = 'suspended'
    expired = 'expired'


class TripStatus(str, enum.Enum):
    REQUESTED = 'REQUESTED'
    MATCHING = 'MATCHING'
    DRIVER_ASSIGNED = 'DRIVER_ASSIGNED'
    DRIVER_EN_ROUTE = 'DRIVER_EN_ROUTE'
    ARRIVED = 'ARRIVED'
    LOADING = 'LOADING'
    IN_TRANSIT = 'IN_TRANSIT'
    ARRIVED_DESTINATION = 'ARRIVED_DESTINATION'
    UNLOADING = 'UNLOADING'
    COMPLETED = 'COMPLETED'
    CANCELLED = 'CANCELLED'
    DISPUTED = 'DISPUTED'


class User(Base):
    """Primary user account — farmers, drivers, experts, and admins."""
    __tablename__ = 'users'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    phone = Column(String(15), unique=True, index=True)
    email = Column(String(255), unique=True, index=True, nullable=True)
    password_hash = Column(String(255), nullable=True)
    full_name = Column(String(100))
    role = Column(Enum(UserRole), default=UserRole.farmer)
    preferred_language = Column(String(10), default='en')
    is_verified = Column(Boolean, default=False)
    is_active = Column(Boolean, default=True)
    is_test = Column(Boolean, default=False, nullable=False)
    avatar_url = Column(String(500), nullable=True)
    fcm_token = Column(String(500), nullable=True)
    date_of_birth = Column(String(10), nullable=True)
    country_code = Column(String(2), default='IN')
    age_category = Column(String(20), nullable=True)  # child_under_9 | minor_9_17 | adult
    account_status = Column(String(32), default='active')  # pending_age_verification | pending_parental_consent | active | suspended
    consent_version = Column(String(20), nullable=True)
    consent_timestamp = Column(DateTime(timezone=True), nullable=True)
    phone_verified_at = Column(DateTime(timezone=True), nullable=True)
    email_verified_at = Column(DateTime(timezone=True), nullable=True)
    google_sub = Column(String(128), nullable=True, index=True)
    auth_provider = Column(String(40), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    farm = relationship('Farm', back_populates='user', uselist=False)
    sessions = relationship('UserSession', back_populates='user')
    diagnosis_reports = relationship('DiagnosisReport', back_populates='user')
    driver_profile = relationship('Driver', back_populates='user', uselist=False)


class Farm(Base):
    """Farm details associated with a user account."""
    __tablename__ = 'farms'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'))
    village = Column(String(100))
    district = Column(String(100))
    state = Column(String(100))
    pincode = Column(String(10))
    latitude = Column(Float, nullable=True)
    longitude = Column(Float, nullable=True)
    total_acres = Column(Float)
    owned_acres = Column(Float)
    leased_acres = Column(Float, default=0)
    gps_boundary = Column(JSON, nullable=True)
    irrigation_method = Column(String(50), nullable=True)
    soil_type = Column(String(50), nullable=True)
    water_source = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship('User', back_populates='farm')
    fields = relationship('Field', back_populates='farm')
    crops = relationship('FarmCrop', back_populates='farm')


class Field(Base):
    """Individual field/plot within a farm."""
    __tablename__ = 'fields'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farm_id = Column(String, ForeignKey('farms.id', ondelete='CASCADE'))
    name = Column(String(100))
    area_acres = Column(Float)
    current_crop = Column(String(100), nullable=True)
    soil_type = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    farm = relationship('Farm', back_populates='fields')


class FarmCrop(Base):
    """Individual crop records within a farm."""
    __tablename__ = 'farm_crops'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farm_id = Column(String, ForeignKey('farms.id', ondelete='CASCADE'))
    crop_name = Column(String(100))
    crop_variety = Column(String(100), nullable=True)
    season = Column(String(50))
    sown_date = Column(DateTime(timezone=True), nullable=True)
    expected_harvest_date = Column(DateTime(timezone=True), nullable=True)
    area_acres = Column(Float)
    expected_yield = Column(Float, nullable=True)
    actual_yield = Column(Float, nullable=True)
    input_cost = Column(Float, nullable=True)
    selling_price = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    farm = relationship('Farm', back_populates='crops')


class DiagnosisReport(Base):
    """AI-generated crop disease diagnosis reports."""
    __tablename__ = 'diagnosis_reports'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farmer_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    farm_id = Column(String, ForeignKey('farms.id', ondelete='SET NULL'), nullable=True)
    field_id = Column(String, ForeignKey('fields.id', ondelete='SET NULL'), nullable=True)
    image_url = Column(String(500))
    crop = Column(String(100))
    disease = Column(String(200))
    scientific_name = Column(String(200), nullable=True)
    confidence = Column(Float)
    severity = Column(String(50))           # healthy | mild | moderate | critical
    evidence = Column(JSON, default=list)
    organic_treatment = Column(JSON, default=list)
    chemical_treatment = Column(JSON, default=list)
    dosage = Column(JSON, default=list)
    prevention = Column(JSON, default=list)
    spray_window = Column(String(200), nullable=True)
    expected_recovery_days = Column(Integer, nullable=True)
    warnings = Column(JSON, default=list)
    model = Column(String(100), default='gemini-2.0-flash')
    model_version = Column(String(20), default='1.0')
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship('User', back_populates='diagnosis_reports')
    images = relationship('DiagnosisImage', back_populates='report')


class DiagnosisImage(Base):
    """Uploaded leaf diagnosis images."""
    __tablename__ = 'diagnosis_images'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    report_id = Column(String, ForeignKey('diagnosis_reports.id', ondelete='CASCADE'))
    file_path = Column(String(500))
    file_size_bytes = Column(Integer)
    mime_type = Column(String(50))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    report = relationship('DiagnosisReport', back_populates='images')


class DiagnosisQuotaDaily(Base):
    """Atomic Free diagnosis counters keyed by user and IST calendar date."""
    __tablename__ = 'diagnosis_quota_daily'
    __table_args__ = (UniqueConstraint('user_id', 'ist_date', name='uq_diagnosis_quota_user_day'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    ist_date = Column(String(10), nullable=False, index=True)
    successful_count = Column(Integer, nullable=False, default=0)
    reserved_count = Column(Integer, nullable=False, default=0)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DiagnosisRequestLog(Base):
    """Idempotency, lifecycle state machine, and operational telemetry for diagnosis requests."""
    __tablename__ = 'diagnosis_request_logs'
    __table_args__ = (UniqueConstraint('user_id', 'request_id', name='uq_diagnosis_request_user_key'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    request_id = Column(String(128), nullable=False)
    request_hash = Column(String(64), nullable=False)
    ist_date = Column(String(10), nullable=False, index=True)
    state = Column(String(24), nullable=False, default='processing', index=True)  # queued, processing, completed, succeeded, failed, cancelled, abstained
    progress_stage = Column(String(50), nullable=True, default='queued')  # queued, validating, analyzing, verifying, saving, completed, failed
    report_id = Column(String, ForeignKey('diagnosis_reports.id', ondelete='SET NULL'), nullable=True)
    error_category = Column(String(80), nullable=True)
    error_message = Column(Text, nullable=True)
    result_payload = Column(JSON, nullable=True)
    retry_count = Column(Integer, default=0, nullable=False)
    provider = Column(String(80), nullable=True)
    processing_ms = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    heartbeat_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)


class DiagnosisQuotaConfig(Base):
    """Extensible plan quota configuration. Only the Free plan is active today."""
    __tablename__ = 'diagnosis_quota_config'

    plan_key = Column(String(30), primary_key=True, default='free')
    daily_limit = Column(Integer, nullable=False, default=3)
    updated_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AgroGPTConversation(Base):
    """Agro GPT chat conversations."""
    __tablename__ = 'agro_gpt_conversations'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farmer_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    title = Column(String(200), default='Farm Assistant Chat')
    language = Column(String(10), default='en')
    context_data = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    messages = relationship('AgroGPTMessage', back_populates='conversation', cascade='all, delete-orphan')


class AgroGPTMessage(Base):
    """Individual Agro GPT messages."""
    __tablename__ = 'agro_gpt_messages'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    conversation_id = Column(String, ForeignKey('agro_gpt_conversations.id', ondelete='CASCADE'), index=True)
    role = Column(String(20))               # user | assistant | system
    content = Column(Text)
    language = Column(String(10), default='en')
    context_references = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    conversation = relationship('AgroGPTConversation', back_populates='messages')


class AIContext(Base):
    """Aggregated farmer context stored for AI retrieval."""
    __tablename__ = 'ai_context'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farmer_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    active_diagnosis_id = Column(String, nullable=True)
    last_known_lat = Column(Float, nullable=True)
    last_known_lon = Column(Float, nullable=True)
    context_json = Column(JSON, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AIUsage(Base):
    """Token & cost tracking for AI models."""
    __tablename__ = 'ai_usage'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farmer_id = Column(String, nullable=True, index=True)
    provider = Column(String(50))
    model = Column(String(100))
    prompt_tokens = Column(Integer, default=0)
    completion_tokens = Column(Integer, default=0)
    latency_ms = Column(Float, default=0.0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class APILog(Base):
    """Structured request logging without keys."""
    __tablename__ = 'api_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    request_id = Column(String(100), index=True)
    user_id = Column(String, nullable=True, index=True)
    endpoint = Column(String(200))
    provider = Column(String(50), nullable=True)
    model = Column(String(100), nullable=True)
    latency_ms = Column(Float)
    status_code = Column(Integer)
    error_code = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class Driver(Base):
    """Verified transport drivers for Agro AI Logistics."""
    __tablename__ = 'drivers'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    driving_licence_number = Column(String(50))
    verification_status = Column(Enum(VerificationStatus), default=VerificationStatus.pending)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    document_expiry = Column(DateTime(timezone=True), nullable=True)
    verification_provider = Column(String(100), default='GovKYC_Verified')
    verification_reference = Column(String(100), nullable=True)
    bank_upi_id = Column(String(100), nullable=True)
    emergency_contact = Column(String(15), nullable=True)
    is_online = Column(Boolean, default=False)
    is_busy = Column(Boolean, default=False)
    current_lat = Column(Float, nullable=True)
    current_lon = Column(Float, nullable=True)
    last_heartbeat = Column(DateTime(timezone=True), nullable=True)
    rating = Column(Float, default=5.0)
    total_trips = Column(Integer, default=0)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship('User', back_populates='driver_profile')
    vehicles = relationship('Vehicle', back_populates='driver')
    trips = relationship('LogisticsTrip', back_populates='driver')


class Vehicle(Base):
    """Agricultural transport vehicles."""
    __tablename__ = 'vehicles'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('drivers.id', ondelete='CASCADE'))
    vehicle_type = Column(String(50))        # Mini Truck | Tata Ace | Eicher | Tata 407 | Tractor Trailer | etc.
    registration_number = Column(String(30), unique=True)
    payload_capacity_tons = Column(Float)
    fuel_type = Column(String(20), default='Diesel')
    fuel_efficiency_kmpl = Column(Float, default=10.0)
    insurance_status = Column(Enum(VerificationStatus), default=VerificationStatus.verified)
    fitness_status = Column(Enum(VerificationStatus), default=VerificationStatus.verified)
    permit_status = Column(Enum(VerificationStatus), default=VerificationStatus.verified)
    rate_per_km = Column(Float, default=35.0)
    base_charge = Column(Float, default=500.0)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    driver = relationship('Driver', back_populates='vehicles')


class LogisticsTrip(Base):
    """Agricultural transportation trips."""
    __tablename__ = 'logistics_trips'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    farmer_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), index=True)
    driver_id = Column(String, ForeignKey('drivers.id', ondelete='SET NULL'), nullable=True, index=True)
    vehicle_id = Column(String, ForeignKey('vehicles.id', ondelete='SET NULL'), nullable=True)
    status = Column(Enum(TripStatus), default=TripStatus.REQUESTED)
    crop_type = Column(String(100))
    quantity_tons = Column(Float)
    pickup_address = Column(String(255))
    pickup_lat = Column(Float)
    pickup_lon = Column(Float)
    dest_address = Column(String(255))
    dest_lat = Column(Float)
    dest_lon = Column(Float)
    distance_km = Column(Float)
    estimated_duration_mins = Column(Integer)
    base_fare = Column(Float)
    distance_fare = Column(Float)
    fuel_component = Column(Float)
    toll_estimate = Column(Float, default=0.0)
    loading_charge = Column(Float, default=200.0)
    unloading_charge = Column(Float, default=200.0)
    platform_fee = Column(Float, default=50.0)
    total_price = Column(Float)
    driver_net_earnings = Column(Float)
    pickup_time = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_reason = Column(String(255), nullable=True)
    rating_by_farmer = Column(Float, nullable=True)
    review_by_farmer = Column(Text, nullable=True)
    routing_source = Column(String(100), default='OpenStreetMap OSRM / Haversine (Real Routing)')
    trip_pin = Column(String(6), nullable=True)              # 6-digit PIN for trip verification
    accepted_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    driver_arrived_at = Column(DateTime(timezone=True), nullable=True)
    sos_triggered = Column(Boolean, default=False)
    share_token = Column(String(64), nullable=True)          # for public trip tracking link
    polyline = Column(Text, nullable=True)                   # encoded Google Maps polyline
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    driver = relationship('Driver', back_populates='trips')
    farmer = relationship('User', foreign_keys='LogisticsTrip.farmer_id')
    events = relationship('TripEvent', back_populates='trip', order_by='TripEvent.created_at')
    locations = relationship('DriverLocation', back_populates='trip', order_by='DriverLocation.recorded_at')


class DriverLocation(Base):
    """Real-time GPS location history for drivers during active trips."""
    __tablename__ = 'driver_locations'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('drivers.id', ondelete='CASCADE'), index=True)
    trip_id = Column(String, ForeignKey('logistics_trips.id', ondelete='CASCADE'), nullable=True, index=True)
    lat = Column(Float, nullable=False)
    lon = Column(Float, nullable=False)
    accuracy_m = Column(Float, nullable=True)       # GPS accuracy in metres
    heading_deg = Column(Float, nullable=True)      # compass heading 0-360
    speed_kmh = Column(Float, nullable=True)        # speed in km/h
    altitude_m = Column(Float, nullable=True)
    recorded_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)

    driver = relationship('Driver')
    trip = relationship('LogisticsTrip', back_populates='locations')


class TripEvent(Base):
    """State machine event log for every trip status change."""
    __tablename__ = 'trip_events'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    trip_id = Column(String, ForeignKey('logistics_trips.id', ondelete='CASCADE'), index=True)
    actor_id = Column(String, nullable=True)        # user_id or driver user_id who triggered the event
    actor_role = Column(String(20), nullable=True)  # 'farmer' | 'driver' | 'system'
    from_status = Column(String(50), nullable=True)
    to_status = Column(String(50), nullable=False)
    note = Column(String(500), nullable=True)
    lat = Column(Float, nullable=True)              # location when event fired
    lon = Column(Float, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    trip = relationship('LogisticsTrip', back_populates='events')


class DriverDocument(Base):
    """KYC / licence / vehicle documents uploaded by drivers for verification."""
    __tablename__ = 'driver_documents'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('drivers.id', ondelete='CASCADE'), index=True)
    doc_type = Column(String(50))   # 'DRIVING_LICENCE' | 'AADHAAR' | 'PAN' | 'RC_BOOK' | 'INSURANCE' | 'FITNESS' | 'PERMIT'
    doc_number = Column(String(100), nullable=True)
    file_path = Column(String(500), nullable=True)  # server-side storage path
    file_url = Column(String(500), nullable=True)   # public URL if cloud-stored
    issued_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    verification_status = Column(Enum(VerificationStatus), default=VerificationStatus.pending)
    rejection_reason = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    reviewed_at = Column(DateTime(timezone=True), nullable=True)

    driver = relationship('Driver')


class FareCalculation(Base):
    """Detailed fare breakdown stored per trip for audit and disputes."""
    __tablename__ = 'fare_calculations'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    trip_id = Column(String, ForeignKey('logistics_trips.id', ondelete='CASCADE'), unique=True, index=True)
    distance_km = Column(Float)
    duration_mins = Column(Integer)
    routing_source = Column(String(100))   # 'GoogleMaps' | 'OSRM' | 'Haversine'
    base_fare = Column(Float)
    distance_fare = Column(Float)
    fuel_cost = Column(Float)
    fuel_price_per_liter = Column(Float)
    fuel_liters = Column(Float)
    toll_estimate = Column(Float, default=0.0)
    loading_charge = Column(Float, default=200.0)
    unloading_charge = Column(Float, default=200.0)
    platform_fee = Column(Float, default=50.0)
    surge_multiplier = Column(Float, default=1.0)
    total_farmer_price = Column(Float)
    driver_net_earnings = Column(Float)
    price_per_quintal = Column(Float, nullable=True)
    calculated_at = Column(DateTime(timezone=True), server_default=func.now())


class LogisticsPartnerApplication(Base):
    """Driver, transport company, and farmer logistics registration applications."""
    __tablename__ = 'logistics_partner_applications'
    __table_args__ = (
        # one company application per account (drafts included; rejected ones are re-opened, not duplicated)
        Index('uq_lpa_one_company_per_user', 'user_id', unique=True,
              sqlite_where=text("partner_type = 'company' AND user_id IS NOT NULL"),
              postgresql_where=text("partner_type = 'company' AND user_id IS NOT NULL")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    application_id = Column(String(50), unique=True, index=True, nullable=False)
    partner_type = Column(String(20), nullable=False, index=True)  # 'individual' | 'company' | 'farmer'
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    status = Column(String(30), default='pending', nullable=False, index=True)  # pending | under_review | documents_required | approved | rejected | suspended
    rejection_reason = Column(Text, nullable=True)
    admin_notes = Column(Text, nullable=True)
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)

    # Common identity
    full_name = Column(String(150), nullable=True, index=True)
    mobile_number = Column(String(20), nullable=False, index=True)
    email = Column(String(150), nullable=True)
    state = Column(String(50), nullable=True, default='Karnataka', index=True)
    district = Column(String(80), nullable=True, index=True)
    taluk = Column(String(80), nullable=True)
    village = Column(String(100), nullable=True)
    pincode = Column(String(10), nullable=True)

    # Specific payload blocks
    personal_data = Column(JSON, default=dict)
    company_data = Column(JSON, default=dict)
    vehicles_data = Column(JSON, default=list)
    documents_data = Column(JSON, default=dict)
    service_areas_data = Column(JSON, default=dict)
    bank_data = Column(JSON, default=dict)
    farmer_data = Column(JSON, default=dict)
    declaration_accepted = Column(Boolean, default=True)
    # Draft-based company wizard (migration 0013). `application_id` is the human-readable
    # AGL-YYYY-XXXXXXXX reference; `id` stays the internal key.
    current_step = Column(Integer, default=1, nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    consent_version = Column(String(20), nullable=True)
    consent_at = Column(DateTime(timezone=True), nullable=True)
    language = Column(String(10), nullable=True)
    risk_flags = Column(JSON, default=list)          # admin only (possible duplicates)
    internal_notes = Column(JSON, default=list)      # admin only, never returned to applicant
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class TransportCompany(Base):
    """Registered transport companies, fleet operators, and logistics businesses."""
    __tablename__ = 'transport_companies'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    application_id = Column(String(50), nullable=True, index=True)
    owner_user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    company_name = Column(String(150), nullable=True, index=True)      # legal name
    business_type = Column(String(50), nullable=True)                  # company type
    owner_name = Column(String(100), nullable=True)
    mobile = Column(String(20), nullable=True, index=True)             # owner mobile, E.164 once verified
    email = Column(String(150), nullable=True)
    gstin = Column(String(30), nullable=True)
    pan = Column(String(20), nullable=True)  # legacy column (0009); new code stores only pan_masked
    state = Column(String(50), nullable=True, default='Karnataka')
    district = Column(String(80), nullable=True, index=True)
    address = Column(Text, nullable=True)
    pincode = Column(String(10), nullable=True)
    logo_url = Column(String(500), nullable=True)
    registration_doc_url = Column(String(500), nullable=True)
    verification_status = Column(String(30), default='pending', index=True)
    rejection_reason = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    fleet_count = Column(Integer, default=0)
    driver_count = Column(Integer, default=0)
    # Wizard fields (migration 0013)
    application_pk = Column(String, ForeignKey('logistics_partner_applications.id', ondelete='CASCADE'), nullable=True, unique=True, index=True)
    trade_name = Column(String(150), nullable=True)
    year_established = Column(Integer, nullable=True)
    operating_states = Column(JSON, default=list)
    taluk = Column(String(80), nullable=True)
    owner_designation = Column(String(80), nullable=True)
    owner_email = Column(String(150), nullable=True)
    owner_phone_verified_at = Column(DateTime(timezone=True), nullable=True)
    owner_id_last4 = Column(String(4), nullable=True)
    pan_masked = Column(String(12), nullable=True)                     # e.g. XXXXX1234X; full PAN never stored
    pan_fingerprint = Column(String(64), nullable=True, index=True)    # keyed hash, duplicate checks only
    years_in_agri_transport = Column(Integer, nullable=True)
    goods_types = Column(JSON, default=list)
    office_phone = Column(String(15), nullable=True)
    whatsapp_phone = Column(String(15), nullable=True)
    contact_email = Column(String(150), nullable=True)
    support_contact_name = Column(String(100), nullable=True)
    support_contact_phone = Column(String(15), nullable=True)
    website = Column(String(200), nullable=True)
    total_vehicles_declared = Column(Integer, nullable=True)
    vehicle_type_counts = Column(JSON, default=dict)
    refrigerated_count = Column(Integer, nullable=True)
    service_districts = Column(JSON, default=list)                     # [{state, district, pincodes[]}]
    accepts_interstate = Column(Boolean, default=False)
    fleet_insurance_details = Column(String(300), nullable=True)
    payout_upi_id = Column(String(80), nullable=True)
    payout_ifsc = Column(String(11), nullable=True)
    payout_account_last4 = Column(String(4), nullable=True)
    payout_account_holder = Column(String(120), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    fleet_vehicles = relationship('CompanyFleetVehicle', back_populates='company', cascade='all, delete-orphan')
    company_drivers = relationship('CompanyDriver', back_populates='company', cascade='all, delete-orphan')
    company_users = relationship('CompanyUser', back_populates='company', cascade='all, delete-orphan')


class CompanyUser(Base):
    """Authorized administrators / owners for a transport company (multi-tenant isolation)."""
    __tablename__ = 'company_users'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    company_id = Column(String, ForeignKey('transport_companies.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    role = Column(String(30), default='owner', nullable=False)  # 'owner' | 'admin' | 'manager'
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship('TransportCompany', back_populates='company_users')


class IndividualDriverVehicle(Base):
    """Multiple vehicles registered under an individual driver partner."""
    __tablename__ = 'individual_driver_vehicles'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    application_id = Column(String(50), nullable=False, index=True)
    driver_id = Column(String, ForeignKey('drivers.id', ondelete='SET NULL'), nullable=True, index=True)
    registration_number = Column(String(30), index=True, nullable=False)
    vehicle_type = Column(String(50), nullable=False)
    brand = Column(String(50), nullable=True)
    model = Column(String(50), nullable=True)
    capacity_tons = Column(Float, nullable=False, default=1.0)
    fuel_type = Column(String(20), default='Diesel')
    rc_document_url = Column(String(500), nullable=True)
    insurance_document_url = Column(String(500), nullable=True)
    fitness_document_url = Column(String(500), nullable=True)
    permit_document_url = Column(String(500), nullable=True)
    photos = Column(JSON, default=list)
    verification_status = Column(String(30), default='pending', index=True)
    rejection_reason = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class CompanyFleetVehicle(Base):
    """Fleet vehicles registered under a transport company."""
    __tablename__ = 'company_fleet_vehicles'
    __table_args__ = (
        Index('uq_company_fleet_live_registration', 'registration_number', unique=True,
              sqlite_where=text("verification_status IN ('pending', 'approved', 'suspended')"), postgresql_where=text("verification_status IN ('pending', 'approved', 'suspended')")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    company_id = Column(String, ForeignKey('transport_companies.id', ondelete='CASCADE'), index=True)
    # Unique among live rows only (partial index, migration 0013); rows in a draft use status 'draft'.
    registration_number = Column(String(30), index=True, nullable=False)
    vehicle_type = Column(String(50), nullable=False)
    brand = Column(String(50), nullable=True)
    model = Column(String(50), nullable=True)
    capacity_tons = Column(Float, nullable=False, default=1.0)
    fuel_type = Column(String(20), default='Diesel')
    rc_document_url = Column(String(500), nullable=True)
    insurance_document_url = Column(String(500), nullable=True)
    fitness_document_url = Column(String(500), nullable=True)
    permit_document_url = Column(String(500), nullable=True)
    photos = Column(JSON, default=list)
    verification_status = Column(String(30), default='pending', index=True)
    rejection_reason = Column(Text, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    make_model = Column(String(80), nullable=True)
    year = Column(Integer, nullable=True)
    capacity_kg = Column(Integer, nullable=True)
    body_type = Column(String(20), nullable=True)
    ownership = Column(String(10), nullable=True)                      # own | leased
    has_refrigeration = Column(Boolean, default=False)
    rc_valid_until = Column(DateTime(timezone=False), nullable=True)
    insurance_expiry = Column(DateTime(timezone=False), nullable=True)
    fitness_expiry = Column(DateTime(timezone=False), nullable=True)
    permit_expiry = Column(DateTime(timezone=False), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship('TransportCompany', back_populates='fleet_vehicles')


class CompanyDriver(Base):
    """Drivers registered under a transport company fleet."""
    __tablename__ = 'company_drivers'
    __table_args__ = (
        Index('uq_company_drivers_live_licence', 'driving_licence_number', unique=True,
              sqlite_where=text("verification_status IN ('pending', 'approved', 'suspended')"), postgresql_where=text("verification_status IN ('pending', 'approved', 'suspended')")),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    company_id = Column(String, ForeignKey('transport_companies.id', ondelete='CASCADE'), index=True)
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    full_name = Column(String(100), nullable=False)
    mobile = Column(String(20), nullable=False, index=True)
    driving_licence_number = Column(String(50), nullable=False)
    licence_expiry = Column(DateTime(timezone=True), nullable=True)
    dl_document_url = Column(String(500), nullable=True)
    identity_document_url = Column(String(500), nullable=True)
    assigned_vehicle_reg = Column(String(30), nullable=True)
    verification_status = Column(String(30), default='pending', index=True)
    rejection_reason = Column(Text, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    is_active = Column(Boolean, default=True)
    licence_class = Column(JSON, default=list)
    assigned_vehicle_id = Column(String, ForeignKey('company_fleet_vehicles.id', ondelete='SET NULL'), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    company = relationship('TransportCompany', back_populates='company_drivers')


class LogisticsCompanyDocument(Base):
    """Private documents for a transport-company application (company, fleet vehicle or company
    driver). Files live in the private driver-docs bucket; only 5-minute signed links are issued.
    Replaced versions are kept (superseded_at set) for audit."""
    __tablename__ = 'logistics_company_documents'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    application_pk = Column(String, ForeignKey('logistics_partner_applications.id', ondelete='CASCADE'), nullable=False, index=True)
    owner_kind = Column(String(10), nullable=False)                    # company | vehicle | driver
    owner_id = Column(String, nullable=True, index=True)               # vehicle/driver id; NULL for company
    doc_type = Column(String(40), nullable=False)
    side = Column(String(10), nullable=True)
    storage_key = Column(String(300), nullable=False)
    content_type = Column(String(40), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    masked_number = Column(String(20), nullable=True)
    expiry_date = Column(DateTime(timezone=False), nullable=True)
    status = Column(String(12), default='pending', nullable=False, index=True)  # pending | approved | rejected
    rejection_reason = Column(Text, nullable=True)
    verified_by = Column(String, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    superseded_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LogisticsAdminAction(Base):
    """Audit log of administrative decisions made on logistics partner registrations."""
    __tablename__ = 'logistics_admin_actions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    admin_id = Column(String, nullable=False, index=True)
    application_id = Column(String(50), nullable=False, index=True)
    target_type = Column(String(40), nullable=True, default='application')  # application | company | company_vehicle | company_driver | individual_vehicle
    target_id = Column(String(80), nullable=True, index=True)
    action = Column(String(50), nullable=False)  # submitted | approve | reject | request_docs | suspend | restore | company_add_vehicle | company_add_driver
    from_status = Column(String(30), nullable=True)
    to_status = Column(String(30), nullable=False)
    reason = Column(Text, nullable=True)
    details = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MarketplaceSeller(Base):
    """Verified input marketplace sellers."""
    __tablename__ = 'marketplace_sellers'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(150))
    seller_type = Column(String(50))        # Authorized Dealer | Krishi Kendra | Co-operative
    license_number = Column(String(100))
    district = Column(String(100))
    state = Column(String(100))
    lat = Column(Float)
    lon = Column(Float)
    rating = Column(Float, nullable=True)
    is_verified = Column(Boolean, default=False)
    is_active = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    products = relationship('MarketplaceProduct', back_populates='seller')


class MarketplaceProduct(Base):
    """Genuine agricultural input products."""
    __tablename__ = 'marketplace_products'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('marketplace_sellers.id', ondelete='CASCADE'))
    title = Column(String(200))
    category = Column(String(50))           # Fertilizer | Pesticide | Seed | Equipment
    brand = Column(String(100))
    manufacturer = Column(String(150), nullable=True)
    description = Column(Text, nullable=True)
    pack_size = Column(String(50))
    pack_size_value = Column(Float, nullable=True) # Numerical size in kg/litre
    unit = Column(String(16), nullable=True) # kg, g, litre, ml, seed, pack
    suitable_crops = Column(JSON, nullable=True)
    image_url = Column(String(1000), nullable=True)
    mrp = Column(Float, nullable=True)
    current_price = Column(Float, nullable=True)
    currency = Column(String(3), nullable=False, default='INR')
    verification_status = Column(String(20), nullable=False, default='pending') # pending | verified | rejected
    is_verified = Column(Boolean, nullable=False, default=False)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    price_status = Column(String(30), nullable=False, default='unverified') # unverified | seller_listed | manufacturer_listed | verified_current | stale | unavailable
    price_verified_at = Column(DateTime(timezone=True), nullable=True)
    availability_verified_at = Column(DateTime(timezone=True), nullable=True)
    source_url = Column(String(1000), nullable=True)
    price_source_url = Column(String(1000), nullable=True)
    registration_reference = Column(String(255), nullable=True)
    in_stock = Column(Boolean, nullable=True)
    stock_count = Column(Integer, nullable=True)
    delivery_charge = Column(Float, nullable=True)
    delivery_estimate_days = Column(Integer, nullable=True)
    data_source = Column(String(255), nullable=True)
    last_updated = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    seller = relationship('MarketplaceSeller', back_populates='products')


class MarketplaceInquiry(Base):
    """Authenticated farmer inquiry for a reviewed agricultural input listing."""
    __tablename__ = 'marketplace_inquiries'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    product_id = Column(String, ForeignKey('marketplace_products.id', ondelete='CASCADE'), nullable=False, index=True)
    seller_id = Column(String, ForeignKey('marketplace_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    message = Column(Text, nullable=False)
    status = Column(String(24), nullable=False, default='new', index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False, index=True)

    product = relationship('MarketplaceProduct')
    seller = relationship('MarketplaceSeller')
    user = relationship('User')


class DroneOperator(Base):
    """Verified agricultural drone scout operators."""
    __tablename__ = 'drone_operators'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(150))
    company = Column(String(150))
    dgca_registration = Column(String(100))
    is_verified = Column(Boolean, default=True)
    lat = Column(Float)
    lon = Column(Float)
    drone_model = Column(String(100))
    rate_per_acre = Column(Float)
    min_booking_charge = Column(Float)
    travel_charge_per_km = Column(Float, default=10.0)
    available_today = Column(Boolean, default=True)
    contact_phone = Column(String(15))
    rating = Column(Float, default=4.9)
    last_updated = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class UserSession(Base):
    """JWT refresh token sessions for multi-device support."""
    __tablename__ = 'user_sessions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    refresh_token = Column(String(500))
    device_info = Column(String(255), nullable=True)
    ip_address = Column(String(50), nullable=True)
    is_active = Column(Boolean, default=True)
    expires_at = Column(DateTime(timezone=True))
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    user = relationship('User', back_populates='sessions')


class CarbonCredit(Base):
    """Carbon offset credits earned by farmers for sustainable practices."""
    __tablename__ = 'carbon_credits'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), index=True)
    tonnes_offset = Column(Float)
    status = Column(String(50))          # pending | verified | paid
    blockchain_hash = Column(String(200), nullable=True)
    payout_amount = Column(Float, nullable=True)
    payout_upi = Column(String(100), nullable=True)
    verification_agency = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    verified_at = Column(DateTime(timezone=True), nullable=True)
    paid_at = Column(DateTime(timezone=True), nullable=True)


class MarketPrice(Base):
    """Mandi / market commodity prices aggregated daily."""
    __tablename__ = 'market_prices'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    commodity = Column(String(100), index=True)
    variety = Column(String(100), nullable=True)
    market_name = Column(String(150))
    state = Column(String(100))
    district = Column(String(100))
    min_price = Column(Float)
    max_price = Column(Float)
    modal_price = Column(Float)
    unit = Column(String(20), default='quintal')
    price_date = Column(DateTime(timezone=True), index=True)
    data_source = Column(String(100), default='Agmarknet / Govt Mandi Data API')


class MandiPriceRecord(Base):
    """Authoritative normalized mandi prices from AGMARKNET, e-NAM, APMC portals, and manual admin entry."""
    __tablename__ = 'mandi_prices'
    __table_args__ = (
        UniqueConstraint('commodity', 'market', 'market_date', 'unit', 'source_name', name='uq_mandi_prices_entry'),
        Index('ix_mandi_prices_comm_mkt_date', 'commodity', 'market', 'market_date'),
        CheckConstraint('min_price > 0 AND max_price > 0 AND modal_price > 0', name='chk_mandi_prices_positive'),
        CheckConstraint('min_price <= modal_price AND modal_price <= max_price', name='chk_mandi_prices_modal_order'),
        CheckConstraint('verified_by IS NULL OR entered_by IS NULL OR verified_by <> entered_by', name='chk_mandi_prices_maker_checker'),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id = Column(String, ForeignKey('mandi_markets.id', ondelete='SET NULL'), nullable=True, index=True)
    commodity_id = Column(String, ForeignKey('mandi_commodities.id', ondelete='SET NULL'), nullable=True, index=True)
    commodity = Column(String(100), nullable=False, index=True)
    variety = Column(String(100), default='', nullable=False)
    grade = Column(String(60), default='', nullable=False)
    market = Column(String(150), nullable=False, index=True)
    district = Column(String(100), nullable=False, index=True)
    state = Column(String(100), nullable=False, index=True)
    taluk = Column(String(100), nullable=True)
    min_price = Column(Float, nullable=False)
    max_price = Column(Float, nullable=False)
    modal_price = Column(Float, nullable=False)
    currency = Column(String(10), default='INR', nullable=False)
    unit = Column(String(20), default='quintal', nullable=False)
    arrival_quantity = Column(Float, nullable=True)
    arrival_unit = Column(String(20), default='quintal', nullable=True)
    market_date = Column(String(10), nullable=False, index=True)  # YYYY-MM-DD
    reporting_date = Column(String(10), nullable=True, index=True)  # YYYY-MM-DD (market reported)
    retrieved_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    origin = Column(String(40), default='official_feed', nullable=False, index=True)
    origin_class = Column(String(20), default='official', nullable=False)  # official, manual, third_party
    source_priority = Column(Integer, default=1, nullable=False)  # 1..6 (lower wins)
    source_name = Column(String(100), nullable=False, default='AGMARKNET')
    source_url = Column(String(500), nullable=True)
    source_ref = Column(String(500), nullable=True)
    source_record_id = Column(String(150), nullable=True)
    entered_by = Column(String, nullable=True, index=True)
    entered_at = Column(DateTime(timezone=True), nullable=True)
    fetched_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    verification_status = Column(String(30), default='verified', nullable=False, index=True)  # draft, pending_verification, verified, rejected, expired
    verified_by = Column(String, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    reject_reason = Column(Text, nullable=True)
    is_manual = Column(Boolean, default=False, nullable=False, index=True)
    is_test = Column(Boolean, default=False, nullable=False, index=True)
    explicit_unverified_publish = Column(Boolean, default=False, nullable=False)
    unit_original = Column(String(30), default='quintal', nullable=False)
    min_price_original = Column(Float, nullable=True)
    max_price_original = Column(Float, nullable=True)
    modal_price_original = Column(Float, nullable=True)
    unit_normalised = Column(String(30), default='Rs/quintal', nullable=False)
    min_price_normalised = Column(Float, nullable=True)
    max_price_normalised = Column(Float, nullable=True)
    modal_price_normalised = Column(Float, nullable=True)
    remarks = Column(Text, nullable=True)
    supersedes_id = Column(String, nullable=True)
    conflict_flag = Column(Boolean, default=False, nullable=False)
    conflict_with_id = Column(String, nullable=True)
    # Phase 2: staff prices publish directly unless an automatic hold applies.
    hold_reason = Column(Text, nullable=True)
    direct_publish = Column(Boolean, default=False, nullable=False)
    bulk_batch_id = Column(String(40), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class MandiMarket(Base):
    """Master directory of genuine APMC and regulated agricultural markets across India."""
    __tablename__ = 'mandi_markets'
    __table_args__ = (
        UniqueConstraint('state', 'district', 'market_name', name='uq_mandi_market_state_dist_name'),
        Index('ix_mandi_markets_state_dist', 'state', 'district'),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    market_name = Column(String(150), nullable=False, index=True)
    district = Column(String(100), nullable=False, index=True)
    state = Column(String(100), nullable=False, index=True)
    taluk = Column(String(100), nullable=True)
    market_type = Column(String(50), default='Principal Yard', nullable=False)
    data_source = Column(String(150), default='Agmarknet / State Agricultural Marketing Board', nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    name_kn = Column(String(150), nullable=True)  # File 20: Kannada name, entered by Super Admin
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MandiCommodity(Base):
    """Canonical commodity catalogue (no seed prices)."""
    __tablename__ = 'mandi_commodities'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    canonical_name = Column(String(100), nullable=False, unique=True, index=True)
    category = Column(String(60), nullable=True)
    default_unit = Column(String(20), default='quintal', nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    name_kn = Column(String(150), nullable=True)  # File 20: Kannada name, entered by Super Admin
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MandiCommodityAlias(Base):
    """Maps alternate commodity spellings (e.g. Paddy -> Paddy (Dhan), Soyabean -> Soybean) to canonical IDs."""
    __tablename__ = 'mandi_commodity_aliases'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    commodity_id = Column(String, ForeignKey('mandi_commodities.id', ondelete='CASCADE'), nullable=False, index=True)
    alias_name = Column(String(100), nullable=False, unique=True, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MandiSyncRun(Base):
    """Tracks every automatic Mandi provider sync attempt (success/partial/failed)."""
    __tablename__ = 'mandi_sync_runs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    provider_name = Column(String(100), nullable=False, index=True)
    status = Column(String(30), nullable=False)  # running, success, partial, failed
    records_fetched = Column(Integer, default=0, nullable=False)
    records_saved = Column(Integer, default=0, nullable=False)
    latest_reporting_date = Column(String(10), nullable=True)
    error_message = Column(Text, nullable=True)
    started_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    triggered_by = Column(String, nullable=True)


class MandiPriceHistory(Base):
    """Insert-only audit history of every change to a MandiPriceRecord."""
    __tablename__ = 'mandi_price_history'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    price_id = Column(String, ForeignKey('mandi_prices.id', ondelete='CASCADE'), nullable=False, index=True)
    action = Column(String(40), nullable=False)
    changed_by = Column(String, nullable=False)
    changed_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    old_values = Column(JSON, nullable=True)
    new_values = Column(JSON, nullable=False)
    reason = Column(Text, nullable=True)
    version_no = Column(Integer, nullable=True)        # File 20: 1, 2, 3 ... per price row; restore targets a version
    source_screen = Column(String(40), nullable=True)  # grid, single, bulk_csv, pdf, restore, undo


class MandiEvidence(Base):
    """Metadata for private evidence uploads (JPG/PNG/WebP/PDF, <= 5 MB, EXIF stripped)."""
    __tablename__ = 'mandi_evidence'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    price_id = Column(String, ForeignKey('mandi_prices.id', ondelete='CASCADE'), nullable=False, index=True)
    storage_path = Column(Text, nullable=False)
    mime = Column(String(80), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    uploaded_by = Column(String, nullable=False)
    exif_stripped = Column(Boolean, default=True, nullable=False)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MandiConflict(Base):
    """Tracks price conflicts between two sources for the same market, commodity, variety, grade, unit, date."""
    __tablename__ = 'mandi_conflicts'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    price_a = Column(String, ForeignKey('mandi_prices.id', ondelete='CASCADE'), nullable=False, index=True)
    price_b = Column(String, ForeignKey('mandi_prices.id', ondelete='CASCADE'), nullable=False, index=True)
    reason = Column(Text, nullable=False)
    status = Column(String(20), default='open', nullable=False, index=True)  # open, resolved
    resolved_by = Column(String, nullable=True)
    resolution = Column(String(30), nullable=True)  # keep_a, keep_b, keep_both, reject_both
    resolved_reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class MandiFreshnessRule(Base):
    """Configurable freshness & suspicious-change thresholds (global, state, market, commodity)."""
    __tablename__ = 'mandi_freshness_rules'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    scope = Column(String(20), default='global', nullable=False)  # global, state, market, commodity
    scope_value = Column(String(150), nullable=True)
    fresh_hours = Column(Integer, default=24, nullable=False)
    delayed_hours = Column(Integer, default=72, nullable=False)
    stale_hours = Column(Integer, default=168, nullable=False)
    suspicious_change_pct = Column(Float, default=40.0, nullable=False)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MandiPublishSettings(Base):
    """Phase 2: thresholds for direct publishing of staff-entered mandi prices. One row (id='global'),
    changed only by Super Admin (audited)."""
    __tablename__ = 'mandi_publish_settings'

    id = Column(String(20), primary_key=True, default='global')
    hold_change_pct = Column(Float, default=30.0, nullable=False)      # hold if modal differs > this from the average
    average_window_days = Column(Integer, default=30, nullable=False)  # window for that average
    max_backdate_days = Column(Integer, default=7, nullable=False)     # older reporting dates are held
    bulk_outlier_share_pct = Column(Float, default=20.0, nullable=False)  # hold the whole file above this share
    undo_window_minutes = Column(Integer, default=30, nullable=False)  # author may undo own entry within this
    stale_days = Column(Integer, default=7, nullable=False)            # greyed after this many days
    old_price_days = Column(Integer, default=2, nullable=False)        # File 20: farmers see an "Old price" label after this many days
    anon_reads_per_minute = Column(Integer, default=60, nullable=False)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MandiDataQualityIssue(Base):
    """Missing/stale/suspicious price queue detected after sync or manual entry."""
    __tablename__ = 'mandi_data_quality_issues'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    issue_type = Column(String(30), nullable=False, index=True)  # missing_today, stale, failed_fetch, duplicate, invalid_range, missing_modal, suspicious_change
    market_id = Column(String, ForeignKey('mandi_markets.id', ondelete='SET NULL'), nullable=True)
    commodity_id = Column(String, ForeignKey('mandi_commodities.id', ondelete='SET NULL'), nullable=True)
    market_name = Column(String(150), nullable=True)
    commodity_name = Column(String(100), nullable=True)
    details = Column(JSON, default=dict)
    detected_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    status = Column(String(20), default='open', nullable=False, index=True)  # open, in_progress, resolved, dismissed
    assigned_to = Column(String, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)


class MandiAdminScope(Base):
    """Market/state assignment scope for Mandi Admins and Supervisors."""
    __tablename__ = 'mandi_admin_scope'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, unique=True, index=True)
    assigned_states = Column(JSON, default=list, nullable=False)
    assigned_market_ids = Column(JSON, default=list, nullable=False)
    assigned_districts = Column(JSON, default=list, nullable=True)  # File 20: None or [] = no district limit (nullable so the additive sync can add it)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MandiCommodityRequest(Base):
    """File 20: Admin or staff ask for a new commodity; only the Super Admin approves (structure is Super Admin only)."""
    __tablename__ = 'mandi_commodity_requests'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name_en = Column(String(100), nullable=False)
    name_kn = Column(String(150), nullable=True)
    category = Column(String(60), nullable=True)
    default_unit = Column(String(20), default='kg', nullable=False)
    note = Column(Text, nullable=True)
    requested_by = Column(String, nullable=False, index=True)
    requested_role = Column(String(30), nullable=True)
    status = Column(String(20), default='pending', nullable=False, index=True)  # pending, approved, rejected
    decided_by = Column(String, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    decision_note = Column(Text, nullable=True)
    commodity_id = Column(String, nullable=True)  # set when approved
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MandiForecast(Base):
    """Separate storage for forecast prices so forecasts are never mixed into actual mandi prices."""
    __tablename__ = 'mandi_forecasts'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    market_id = Column(String, ForeignKey('mandi_markets.id', ondelete='SET NULL'), nullable=True)
    commodity_id = Column(String, ForeignKey('mandi_commodities.id', ondelete='SET NULL'), nullable=True)
    forecast_date = Column(String(10), nullable=False, index=True)
    modal_price = Column(Float, nullable=False)
    unit = Column(String(30), default='quintal', nullable=False)
    source_name = Column(String(100), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class WeatherCache(Base):
    """Cached weather API responses."""
    __tablename__ = 'weather_cache'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    pincode = Column(String(10), index=True)
    lat = Column(Float, nullable=True)
    lon = Column(Float, nullable=True)
    data = Column(JSON)
    data_source = Column(String(100), default='OpenWeatherMap Live API')
    fetched_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True))


# ── PHASE 1: ADMIN, SUBSCRIPTIONS, ENTITLEMENTS & PAYMENTS ──────

class AdminUserRole(str, enum.Enum):
    super_admin = 'super_admin'
    admin = 'admin'
    supervisor = 'supervisor'
    staff = 'staff'
    listing_reviewer = 'listing_reviewer'
    seller_reviewer = 'seller_reviewer'
    plan_manager = 'plan_manager'
    payment_manager = 'payment_manager'
    payment_staff = 'payment_staff'
    support_agent = 'support_agent'
    content_manager = 'content_manager'
    analyst = 'analyst'


class FeatureState(str, enum.Enum):
    enabled = 'enabled'
    disabled = 'disabled'
    maintenance = 'maintenance'
    not_configured = 'not_configured'


class PlatformFeature(Base):
    __tablename__ = 'platform_features'

    key = Column(String(50), primary_key=True)
    name = Column(String(100), nullable=False)
    state = Column(String(20), default='disabled', nullable=False) # enabled, disabled, maintenance, not_configured
    implemented = Column(Boolean, default=True, nullable=False)
    config = Column(JSON, default=dict, nullable=False)
    revision = Column(Integer, default=1, nullable=False)
    changed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    changed_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    reason = Column(Text, nullable=True)

    changer = relationship('User')


class PlatformFeatureHistory(Base):
    __tablename__ = 'platform_feature_history'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    feature_key = Column(String(50), nullable=False, index=True)
    state = Column(String(20), nullable=False)
    config = Column(JSON, nullable=False)
    revision = Column(Integer, nullable=False)
    changed_by = Column(String, nullable=True)
    changed_at = Column(DateTime(timezone=True), server_default=func.now())
    reason = Column(Text, nullable=True)


class AdminUser(Base):
    __tablename__ = 'admin_users'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), unique=True, index=True)
    role = Column(Enum(AdminUserRole), nullable=False)
    hierarchy_level = Column(String(30), default='STAFF', nullable=True) # SUPER_ADMIN_HEAD, ADMIN, SUPERVISOR, STAFF
    permissions = Column(JSON, default=dict, nullable=True) # granular module->actions matrix
    departments = Column(JSON, default=list, nullable=True) # assigned department slugs for Level 2/3/4 scoping
    team_id = Column(String(64), nullable=True, index=True) # assigned team for Level 3/4 scoping
    permission_expires_at = Column(DateTime(timezone=True), nullable=True)
    assigned_by = Column(String, nullable=True)
    is_active = Column(Boolean, default=True)
    mfa_enforced = Column(Boolean, default=True, nullable=False)
    session_version = Column(Integer, default=1, nullable=False)
    # Region scope for Mid Admins and Staff: list of {"state": ..., "district": ...}; empty = all regions.
    regions = Column(JSON, default=list, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship('User')


class FarmerAppProfile(Base):
    """Farmer onboarding profile + farms for users who sign in through the backend (phone/email OTP).
    Google sign-ins keep using Supabase `farmer_profiles`; those tables only accept Supabase sessions, so
    OTP farmers previously could not save onboarding at all. Farms (with nested crops) are stored as JSON
    because the app always reads and writes the whole list."""
    __tablename__ = 'farmer_app_profiles'

    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    full_name = Column(String(120), nullable=False, default="")
    language = Column(String(10), nullable=False, default="kn")
    state = Column(String(80), nullable=False, default="")
    district = Column(String(80), nullable=False, default="")
    taluk = Column(String(80), nullable=False, default="")
    village = Column(String(120), nullable=False, default="", index=True)
    notification_preferences = Column(JSON, nullable=True)
    onboarding_status = Column(String(10), nullable=False, default="draft")
    farms = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class CommunityPestReport(Base):
    """Village-level pest sightings shown in Pest Radar. Reporter identity is never returned publicly."""
    __tablename__ = 'community_pest_reports'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    crop = Column(String(60), nullable=False)
    symptom = Column(String(500), nullable=False)
    village = Column(String(120), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class AdminRolePermission(Base):
    """Super-Admin-editable permissions per admin role and module. Overrides the code defaults
    (DEFAULT_ROLE_PERMISSIONS); individual admins can still carry narrower custom overrides."""
    __tablename__ = 'admin_role_permissions'
    __table_args__ = (UniqueConstraint('role', 'module', name='uq_admin_role_permission'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    role = Column(String(40), nullable=False, index=True)
    module = Column(String(60), nullable=False)
    actions = Column(JSON, nullable=False, default=list)
    updated_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PendingChange(Base):
    """Maker-checker queue: a sensitive change proposed by one admin takes effect only after a Super Admin
    approves it (or immediately when the Super Admin makes it). `before` keeps the previous value so an
    applied change can be rolled back in one step."""
    __tablename__ = 'admin_pending_changes'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    change_type = Column(String(50), nullable=False, index=True)
    target_key = Column(String(200), nullable=False, index=True)
    summary = Column(String(300), nullable=False, default="")
    payload = Column(JSON, nullable=False, default=dict)
    before = Column(JSON, nullable=True)
    reason = Column(String(500), nullable=False, default="")
    # pending -> approved (scheduled) -> applied -> rolled_back; or pending -> rejected / cancelled; failed
    status = Column(String(20), nullable=False, default='pending', index=True)
    proposed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    proposed_level = Column(String(30), nullable=True)
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    review_reason = Column(String(500), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    effective_at = Column(DateTime(timezone=True), nullable=True, index=True)
    applied_at = Column(DateTime(timezone=True), nullable=True)
    rolled_back_at = Column(DateTime(timezone=True), nullable=True)
    error = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class PlatformSetting(Base):
    """Server-side settings edited from the admin panel (never hardcoded in clients), e.g. AI usage limits."""
    __tablename__ = 'platform_settings'

    key = Column(String(80), primary_key=True)
    value = Column(JSON, nullable=False, default=dict)
    updated_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AiUsageCounter(Base):
    """Atomic per-account AI usage counters. `bucket` is an IST day (2026-12-08) or hour (2026-12-08T14)."""
    __tablename__ = 'ai_usage_counters'
    __table_args__ = (UniqueConstraint('subject', 'feature', 'bucket', name='uq_ai_usage_counter'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    subject = Column(String(120), nullable=False, index=True)   # user id
    feature = Column(String(40), nullable=False)                 # agrogpt_day, agrogpt_hour, spend_day:<provider>
    bucket = Column(String(20), nullable=False, index=True)
    count = Column(Integer, nullable=False, default=0)
    amount_minor = Column(Integer, nullable=False, default=0)    # estimated spend in paise (spend buckets)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AdminAlert(Base):
    """Owner-facing alerts raised by the server (e.g. AI spend nearing its cap). Shown in the admin panel."""
    __tablename__ = 'admin_alerts'
    __table_args__ = (UniqueConstraint('dedupe_key', name='uq_admin_alert_dedupe'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    kind = Column(String(50), nullable=False, index=True)
    severity = Column(String(10), nullable=False, default='warning')  # info, warning, critical
    message = Column(String(500), nullable=False)
    dedupe_key = Column(String(160), nullable=False)
    acknowledged_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    acknowledged_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class FeatureInterest(Base):
    """'Notify me' for Coming-soon features, with the consent the user gave (never used for sales calls)."""
    __tablename__ = 'feature_interest'
    __table_args__ = (UniqueConstraint('user_id', 'feature_key', name='uq_feature_interest'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    feature_key = Column(String(50), nullable=False, index=True)
    consent_text = Column(String(300), nullable=False)
    consent_version = Column(String(20), nullable=False)
    consented_at = Column(DateTime(timezone=True), nullable=False)
    withdrawn_at = Column(DateTime(timezone=True), nullable=True)


class AdminMfaFactor(Base):
    """TOTP second factor for an administrator. Stored in its own table (not on admin_users) so the
    secret is isolated, RLS-locked and can be rolled out without altering an existing table.
    `secret_enc` is Fernet-encrypted; `enrolled_at` is NULL while enrolment is still pending."""
    __tablename__ = 'admin_mfa_factors'

    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), primary_key=True)
    secret_enc = Column(Text, nullable=False)
    enrolled_at = Column(DateTime(timezone=True), nullable=True)
    last_used_step = Column(Integer, default=0, nullable=False)  # replay protection (30s time-steps)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AdminAccessRequest(Base):
    """Queue for staff members requesting access to the Agro AI admin panel."""
    __tablename__ = 'admin_access_requests'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    email = Column(String(255), unique=True, nullable=False, index=True)
    full_name = Column(String(100), nullable=False)
    requested_role = Column(String(50), default='support_agent', nullable=False)
    notes = Column(Text, nullable=True)
    status = Column(String(20), default='pending', nullable=False) # pending, approved, rejected
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship('User', foreign_keys=[user_id])
    reviewer = relationship('User', foreign_keys=[reviewed_by])


class SubscriptionPlan(Base):
    __tablename__ = 'subscription_plans'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    slug = Column(String(50), unique=True, nullable=False, index=True)
    status = Column(String(20), default='draft', nullable=False) # draft, published, paused, archived
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    versions = relationship('SubscriptionPlanVersion', back_populates='plan', cascade='all, delete-orphan')


class SubscriptionPlanVersion(Base):
    __tablename__ = 'subscription_plan_versions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    plan_id = Column(String, ForeignKey('subscription_plans.id', ondelete='CASCADE'), nullable=False, index=True)
    version = Column(Integer, nullable=False)
    name = Column(String(100), nullable=False)
    description = Column(Text, nullable=True)
    price_minor = Column(Integer, nullable=False) # e.g. 19900 = ₹199.00
    currency = Column(String(10), default='INR', nullable=False)
    billing_interval = Column(String(20), nullable=False) # monthly, quarterly, yearly, lifetime
    trial_days = Column(Integer, default=0, nullable=False)
    benefits = Column(JSON, default=list, nullable=False)
    is_published = Column(Boolean, default=False, nullable=False)
    available_from = Column(DateTime(timezone=True), nullable=True)
    available_until = Column(DateTime(timezone=True), nullable=True)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    # File 22: Kannada text (draft for native review), hidden plans (built but not sold), display order, add-on products
    name_kn = Column(String(120), nullable=True)
    description_kn = Column(Text, nullable=True)
    hidden = Column(Boolean, default=False, nullable=False)
    sort_order = Column(Integer, default=100, nullable=False)
    is_addon = Column(Boolean, default=False, nullable=False)
    is_popular = Column(Boolean, default=False, nullable=False)   # "Most popular" badge: set only by the Super Admin flow

    plan = relationship('SubscriptionPlan', back_populates='versions')
    entitlements = relationship('PlanEntitlement', back_populates='plan_version', cascade='all, delete-orphan')


class PlanEntitlement(Base):
    __tablename__ = 'plan_entitlements'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    plan_version_id = Column(String, ForeignKey('subscription_plan_versions.id', ondelete='CASCADE'), nullable=False, index=True)
    feature_key = Column(String(50), nullable=False) # kisan_chat, diagnose_leaf, mandi_price, etc.
    enabled = Column(Boolean, default=True, nullable=False)
    usage_limit = Column(Integer, nullable=True) # None = unlimited
    limit_period = Column(String(20), nullable=True) # daily, monthly, total
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    plan_version = relationship('SubscriptionPlanVersion', back_populates='entitlements')


class UserSubscription(Base):
    __tablename__ = 'user_subscriptions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    plan_version_id = Column(String, ForeignKey('subscription_plan_versions.id'), nullable=False)
    status = Column(String(20), default='active', nullable=False) # trialing, active, past_due, canceled, expired
    current_period_start = Column(DateTime(timezone=True), server_default=func.now())
    current_period_end = Column(DateTime(timezone=True), nullable=False)
    cancel_at_period_end = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())
    # File 22: which payment environment bought it (NULL = created before this column existed) and which order
    environment = Column(String(12), nullable=True)   # sandbox | production
    source_order_id = Column(String, nullable=True)

    user = relationship('User')
    plan_version = relationship('SubscriptionPlanVersion')


class SubscriptionUsage(Base):
    __tablename__ = 'subscription_usage'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    feature_key = Column(String(50), nullable=False)
    period_start = Column(DateTime(timezone=True), nullable=False)
    used = Column(Integer, default=0, nullable=False)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class PlanCreditHold(Base):
    """One paid-plan credit taken for one request. Idempotent per (user, feature, request) and given back on AI failure."""
    __tablename__ = 'plan_credit_holds'
    __table_args__ = (UniqueConstraint('user_id', 'feature', 'request_id', name='uq_plan_credit_hold'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    feature = Column(String(50), nullable=False)
    request_id = Column(String(128), nullable=False)
    counter_bucket = Column(String(120), nullable=False)   # subscription id + billing-period number
    state = Column(String(12), default='held', nullable=False)   # held | released
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PaymentLedgerEntry(Base):
    """Append-only money ledger for plan orders (never updated or deleted)."""
    __tablename__ = 'payment_ledger'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, nullable=False, index=True)
    user_id = Column(String, nullable=True, index=True)
    kind = Column(String(20), nullable=False)   # charge | refund | upgrade_credit
    amount_minor = Column(Integer, nullable=False)
    currency = Column(String(10), default='INR', nullable=False)
    environment = Column(String(12), nullable=True)
    reference = Column(String(120), nullable=True)   # provider payment/refund id
    actor = Column(String, nullable=True)
    note = Column(String(300), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SubscriptionReminder(Base):
    """Which renewal reminder was already raised for which subscription (one per kind)."""
    __tablename__ = 'subscription_reminders'
    __table_args__ = (UniqueConstraint('subscription_id', 'kind', name='uq_subscription_reminder'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    subscription_id = Column(String, nullable=False, index=True)
    user_id = Column(String, nullable=False, index=True)
    kind = Column(String(12), nullable=False)   # d5 | d1 | d0
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PlanApprovalRequest(Base):
    """Admin asks the Super Admin to publish a draft plan version (or roll one back)."""
    __tablename__ = 'plan_approval_requests'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    plan_id = Column(String, nullable=False, index=True)
    version_id = Column(String, nullable=False, index=True)
    kind = Column(String(12), default='publish', nullable=False)   # publish
    status = Column(String(12), default='pending', nullable=False)   # pending | approved | rejected
    note = Column(String(300), nullable=True)
    requested_by = Column(String, nullable=True)
    decided_by = Column(String, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PaymentOrder(Base):
    __tablename__ = 'payment_orders'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    plan_version_id = Column(String, ForeignKey('subscription_plan_versions.id'), nullable=False)
    amount_minor = Column(Integer, nullable=False)
    currency = Column(String(10), default='INR', nullable=False)
    status = Column(String(20), default='created', nullable=False) # created, attempted, paid, failed, refunded
    provider = Column(String(30), default='cashfree', nullable=False)
    provider_order_id = Column(String(100), unique=True, nullable=True)
    receipt = Column(String(100), nullable=True)
    notes = Column(JSON, default=dict, nullable=True)
    environment = Column(String(12), nullable=True)   # sandbox | production (NULL = before File 22)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class PaymentTransaction(Base):
    __tablename__ = 'payment_transactions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('payment_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    amount_minor = Column(Integer, nullable=False)
    currency = Column(String(10), default='INR', nullable=False)
    status = Column(String(20), nullable=False) # success, failed, refunded, pending
    provider = Column(String(30), default='cashfree', nullable=False)
    provider_payment_id = Column(String(100), unique=True, nullable=True)
    provider_signature = Column(String(255), nullable=True)
    error_code = Column(String(50), nullable=True)
    error_description = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class PaymentWebhookEvent(Base):
    __tablename__ = 'payment_webhook_events'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    provider = Column(String(30), default='cashfree', nullable=False)
    provider_event_id = Column(String(100), nullable=False)
    event_type = Column(String(100), nullable=False)
    payload = Column(JSON, nullable=False)
    processed = Column(Boolean, default=False, nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=True)
    error_log = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AdminAuditLog(Base):
    __tablename__ = 'admin_audit_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    actor_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    actor_role = Column(String(30), nullable=False)
    action = Column(String(100), nullable=False, index=True)
    target_entity = Column(String(100), nullable=False, index=True)
    target_id = Column(String(100), nullable=True)
    details = Column(JSON, default=dict)
    ip_address = Column(String(50), nullable=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DataRequest(Base):
    __tablename__ = 'data_requests'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    # Empty for a web deletion request whose email or phone matches no account.
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=True, index=True)
    request_type = Column(String(30), nullable=False)  # 'export', 'delete'
    status = Column(String(30), default='pending', nullable=False)  # 'pending', 'processing', 'completed', 'rejected'
    details = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())
    assigned_to = Column(String, nullable=True)
    priority = Column(String(20), default='normal', nullable=True)
    category = Column(String(50), default='privacy', nullable=True)
    processed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    processed_at = Column(DateTime(timezone=True), nullable=True)
    admin_notes = Column(Text, nullable=True)


# ── BROADCAST POSTS & PROMOTIONAL OFFERS (APPROVAL ARCHITECTURE) ──

class BroadcastType(str, enum.Enum):
    post = 'post'
    offer = 'offer'
    advisory = 'advisory'


class BroadcastStatus(str, enum.Enum):
    draft = 'draft'
    pending_approval = 'pending_approval'
    approved = 'approved'
    rejected = 'rejected'
    archived = 'archived'


class BroadcastItem(Base):
    """Posts, updates, announcements, and promotional offers for farmers."""
    __tablename__ = 'broadcast_items'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    item_type = Column(Enum(BroadcastType), default=BroadcastType.post, nullable=False)
    title = Column(String(200), nullable=False)
    content = Column(Text, nullable=False)
    
    # Offer specific fields
    discount_percent = Column(Float, nullable=True)
    discount_code = Column(String(50), nullable=True)
    target_plan_slug = Column(String(50), nullable=True)
    banner_url = Column(String(500), nullable=True)
    tags = Column(JSON, default=list)
    
    # Status & Super Admin Approval
    status = Column(Enum(BroadcastStatus), default=BroadcastStatus.draft, nullable=False)
    
    created_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    
    approved_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    super_admin_notes = Column(Text, nullable=True)
    
    language = Column(String(20), default='en', nullable=True)
    category = Column(String(50), default='general', nullable=True)
    target_region = Column(String(100), nullable=True)
    valid_from = Column(DateTime(timezone=True), nullable=True)
    valid_until = Column(DateTime(timezone=True), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    author = relationship('User', foreign_keys=[created_by])
    approver = relationship('User', foreign_keys=[approved_by])


class GovernmentScheme(Base):
    """Real Central and State Government agricultural subsidy & support schemes."""
    __tablename__ = 'government_schemes'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    slug = Column(String(100), unique=True, nullable=False, index=True)
    title = Column(String(255), nullable=False)
    short_description = Column(Text, nullable=False)
    benefit_summary = Column(String(255), nullable=False)  # e.g. "₹6,000/yr Direct Cash Transfer"
    benefit_amount = Column(String(100), nullable=True)   # e.g. "₹6,000 / year"
    category = Column(String(100), nullable=False)        # Income Support, Crop Insurance, Irrigation, Credit, Mechanization, etc.
    level = Column(String(50), default="central")         # central, state
    state = Column(String(100), nullable=True)            # None for all-India central, or specific state
    
    # Eligibility constraints
    min_land_acres = Column(Float, nullable=True, default=0.0)
    max_land_acres = Column(Float, nullable=True)         # None = any size, or e.g. 5.0 for small/marginal
    eligible_crops = Column(JSON, default=list)           # [] = all crops
    eligible_farmer_types = Column(JSON, default=list)    # ["small", "marginal", "all"]
    eligible_states = Column(JSON, default=list)          # [] = all states
    
    # Details & Application
    application_portal = Column(String(500), nullable=False)
    application_process = Column(Text, nullable=True)
    required_documents = Column(JSON, default=list)
    key_highlights = Column(JSON, default=list)
    is_active = Column(Boolean, default=True, nullable=False)
    # Phase 2: shown on the website and in the app so farmers can check the official page themselves.
    official_source_url = Column(String(500), nullable=True)
    last_verified_at = Column(DateTime(timezone=True), nullable=True)
    last_verified_by = Column(String, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


# ── AGRO AI MART: FARM-TO-CONSUMER FRESH PRODUCE MARKETPLACE ───

class SchemeOutdatedReport(Base):
    """Phase 2: a farmer's 'this scheme information looks out of date' report, worked by content staff."""
    __tablename__ = 'scheme_outdated_reports'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    scheme_id = Column(String, ForeignKey('government_schemes.id', ondelete='CASCADE'), nullable=False, index=True)
    note = Column(Text, nullable=True)
    reporter_user_id = Column(String, nullable=True)
    status = Column(String(20), default='open', nullable=False, index=True)  # open, resolved, dismissed
    resolved_by = Column(String, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    resolution_note = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class SiteContent(Base):
    """Phase 2: admin-managed text pages (About Us). Nothing is shown until an admin publishes it."""
    __tablename__ = 'site_content'
    __table_args__ = (UniqueConstraint('key', 'locale', name='uq_site_content_key_locale'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    key = Column(String(50), nullable=False, index=True)       # e.g. about
    locale = Column(String(10), default='en', nullable=False)  # en, kn, hi
    draft_title = Column(String(200), nullable=True)
    draft_body = Column(Text, nullable=True)
    draft_updated_by = Column(String, nullable=True)
    draft_updated_at = Column(DateTime(timezone=True), nullable=True)
    published_title = Column(String(200), nullable=True)
    published_body = Column(Text, nullable=True)
    published_by = Column(String, nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)


class MartCategory(Base):
    __tablename__ = 'mart_categories'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    slug = Column(String(50), unique=True, nullable=False, index=True) # vegetables, fruits, leafy-greens
    name_en = Column(String(100), nullable=False)
    name_hi = Column(String(100), nullable=False)
    name_kn = Column(String(100), nullable=False)
    icon = Column(String(20), default='🥬', nullable=False)
    sort_order = Column(Integer, default=0, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)

    # ── Mart Phase 1 (multi-category marketplace) — additive columns, see 0018_agro_ai_mart_phase1.sql ──
    parent_id = Column(String, ForeignKey('mart_categories.id', ondelete='SET NULL'), nullable=True, index=True)
    local_names = Column(JSON, nullable=True)            # {"hi": "...", "kn": "...", ...}
    description = Column(Text, nullable=True)
    regulated = Column(Boolean, default=False, nullable=False)           # pesticides / fertilisers / seeds
    publishing_enabled = Column(Boolean, default=True, nullable=False)   # regulated → False until Super Admin enables
    allowed_seller_types = Column(JSON, nullable=True)   # ["general", "fertilizer_only"]; None = general only
    field_set = Column(String(30), default='common', nullable=False)     # common | fertiliser | fresh_produce
    required_fields = Column(JSON, nullable=True)        # extra attribute schema: [{key,label,type,required,options,public}]
    required_documents = Column(JSON, nullable=True)     # seller licence types needed: ["fertilizer_licence"]
    stale_stock_hours = Column(Integer, nullable=True)   # fresh produce: hide when stock not confirmed in N h
    returns_allowed = Column(Boolean, nullable=True)     # perishable returns configurable per category
    return_window_hours = Column(Integer, nullable=True)
    gst_rate_bps = Column(Integer, nullable=True)       # Phase 2: GST rate in basis points (1800 = 18%), Super Admin
    hsn_code = Column(String(10), nullable=True)
    commission_bps = Column(Integer, nullable=True)     # Phase 2: per-category platform commission override
    is_test = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=True, server_default=func.now())
    updated_at = Column(DateTime(timezone=True), nullable=True, onupdate=func.now())


class MartCatalogItem(Base):
    """Admin-curated reference produce item types (e.g. Tomato, Onion, Spinach)."""
    __tablename__ = 'mart_catalog_items'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    category_id = Column(String, ForeignKey('mart_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    slug = Column(String(100), unique=True, nullable=False, index=True)
    name_en = Column(String(100), nullable=False)
    name_hi = Column(String(100), nullable=False)
    name_kn = Column(String(100), nullable=False)
    allowed_units = Column(JSON, default=lambda: ['kg', '500g', 'bunch', 'piece', 'dozen'], nullable=False)
    image_url = Column(String(500), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)

    category = relationship('MartCategory')


class MartServiceRegion(Base):
    """Regions (State/District) opened by Head Super Admin for Mart operations."""
    __tablename__ = 'mart_service_regions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    state = Column(String(100), nullable=False, index=True)
    district = Column(String(100), nullable=False, index=True)
    pincodes = Column(JSON, default=list, nullable=False) # list of active PIN codes
    is_enabled = Column(Boolean, default=True, nullable=False)
    opened_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    opened_at = Column(DateTime(timezone=True), server_default=func.now())


class MartSellerProfile(Base):
    """Verified farmer seller profile applying to sell produce on Agro AI Mart."""
    __tablename__ = 'mart_seller_profiles'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), unique=True, index=True, nullable=False)
    farm_name = Column(String(150), nullable=False)
    contact_phone = Column(String(20), nullable=False)
    state = Column(String(100), nullable=False)
    district = Column(String(100), nullable=False)
    village = Column(String(150), nullable=False)
    service_pincodes = Column(JSON, default=list, nullable=False) # PIN codes the farmer can deliver to or allow pickup from
    fulfilment_modes = Column(JSON, default=lambda: ['pickup', 'delivery'], nullable=False)
    
    # State machine: DRAFT, SUBMITTED, UNDER_REVIEW, INFO_REQUIRED, APPROVED, REJECTED, SUSPENDED
    status = Column(String(30), default='DRAFT', nullable=False, index=True)
    
    # Verification Checklist
    proof_type = Column(String(100), nullable=True) # e.g. 'Pahani / RTC (Karnataka)', '7/12 Extract', 'FPO Letter'
    proof_document_url = Column(String(500), nullable=True)
    phone_verified = Column(Boolean, default=True, nullable=False)
    staff_call_completed = Column(Boolean, default=False, nullable=False)
    declaration_cultivates_produce = Column(Boolean, default=False, nullable=False)
    review_notes = Column(Text, nullable=True)
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    user = relationship('User', foreign_keys=[user_id])
    reviewer = relationship('User', foreign_keys=[reviewed_by])


class MartListing(Base):
    """Farmer product listing for fresh produce."""
    __tablename__ = 'mart_listings'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_seller_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    catalog_item_id = Column(String, ForeignKey('mart_catalog_items.id'), nullable=False, index=True)
    title = Column(String(150), nullable=False)
    description = Column(Text, nullable=True)
    price_minor = Column(Integer, nullable=False) # Price in paise (e.g. 4000 = ₹40.00)
    currency = Column(String(10), default='INR', nullable=False)
    unit = Column(String(20), default='kg', nullable=False) # kg, 500g, bunch, piece, dozen
    min_order_qty = Column(Float, default=1.0, nullable=False)
    stock_quantity = Column(Float, default=0.0, nullable=False)
    harvest_date = Column(String(50), nullable=False) # e.g. '2026-10-14'
    available_from = Column(DateTime(timezone=True), server_default=func.now())
    fulfilment_type = Column(String(30), default='BOTH', nullable=False) # PICKUP, DELIVERY, BOTH
    
    # State machine: DRAFT, SUBMITTED, UNDER_REVIEW, INFO_REQUIRED, APPROVED, REJECTED, PAUSED, SUSPENDED, ARCHIVED
    status = Column(String(30), default='DRAFT', nullable=False, index=True)
    rejection_reason = Column(Text, nullable=True)
    
    is_organic_claim = Column(Boolean, default=False, nullable=False)
    claim_reviewed = Column(Boolean, default=False, nullable=False)
    photos = Column(JSON, default=list, nullable=False)
    submitted_by = Column(String, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    review_notes = Column(Text, nullable=True)

    # Differentiating Features: Trust Passport lot & Surplus Rescue
    batch_number = Column(String(50), nullable=True) # Trust Passport lot reference
    is_surplus = Column(Boolean, default=False, nullable=False) # Surplus Rescue offer
    surplus_discount_percent = Column(Float, default=0.0, nullable=False)
    surplus_valid_until = Column(DateTime(timezone=True), nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    seller = relationship('MartSellerProfile')
    catalog_item = relationship('MartCatalogItem')


class MartOrder(Base):
    """Direct consumer-to-farmer order (one farm per order)."""
    __tablename__ = 'mart_orders'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_number = Column(String(50), unique=True, nullable=False, index=True)
    customer_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    seller_id = Column(String, ForeignKey('mart_seller_profiles.id'), nullable=False, index=True)
    
    # State machine: PLACED, ACCEPTED_BY_SELLER, PREPARING, READY_FOR_PICKUP, OUT_FOR_DELIVERY, COMPLETED, CANCELLED, REJECTED, DISPUTED
    status = Column(String(30), default='PLACED', nullable=False, index=True)
    fulfilment_type = Column(String(30), default='DELIVERY', nullable=False) # DELIVERY or PICKUP
    delivery_address = Column(JSON, nullable=False)
    delivery_pincode = Column(String(10), nullable=False, index=True)
    
    subtotal_minor = Column(Integer, nullable=False)
    delivery_fee_minor = Column(Integer, default=0, nullable=False)
    total_minor = Column(Integer, nullable=False)
    currency = Column(String(10), default='INR', nullable=False)
    
    # Pilot payment rules: Pay directly to farmer (Cash / UPI)
    payment_method = Column(String(50), default='PAY_ON_DELIVERY', nullable=False)
    payment_status = Column(String(50), default='NOT_COLLECTED_BY_PLATFORM', nullable=False)
    seller_payment_confirmed = Column(Boolean, default=False, nullable=False)
    
    cancellation_reason = Column(Text, nullable=True)
    dispute_notes = Column(Text, nullable=True)
    
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())

    customer = relationship('User')
    seller = relationship('MartSellerProfile')
    items = relationship('MartOrderItem', back_populates='order', cascade='all, delete-orphan')


class MartOrderItem(Base):
    __tablename__ = 'mart_order_items'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    listing_id = Column(String, ForeignKey('mart_listings.id'), nullable=False)
    item_title = Column(String(150), nullable=False)
    unit = Column(String(20), nullable=False)
    unit_price_minor = Column(Integer, nullable=False)
    quantity = Column(Float, nullable=False)
    total_minor = Column(Integer, nullable=False)

    order = relationship('MartOrder', back_populates='items')
    listing = relationship('MartListing')


class MartOrderStatusHistory(Base):
    __tablename__ = 'mart_order_status_history'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    from_status = Column(String(30), nullable=True)
    to_status = Column(String(30), nullable=False)
    actor_id = Column(String, nullable=True)
    actor_role = Column(String(50), nullable=True) # customer, seller, admin
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartOrderIdempotency(Base):
    """Maps (user, Idempotency-Key) -> the order that request created.

    Guarantees that a retried or double-tapped checkout request never creates a
    second order or takes stock twice. ``request_hash`` detects a key being
    reused with a different payload (a client bug that must not be silently
    treated as a retry).
    """
    __tablename__ = 'mart_order_idempotency'
    __table_args__ = (UniqueConstraint('user_id', 'idem_key', name='uq_mart_idem_user_key'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, index=True)
    idem_key = Column(String(128), nullable=False)
    request_hash = Column(String(64), nullable=False)
    order_id = Column(String, ForeignKey('mart_orders.id', ondelete='CASCADE'), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class MartWaitlist(Base):
    """Waitlist of customers requesting farm-to-consumer delivery in unserved PIN codes."""
    __tablename__ = 'mart_waitlist'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    phone = Column(String(20), nullable=True)
    pincode = Column(String(10), nullable=False, index=True)
    district = Column(String(100), nullable=True)
    state = Column(String(100), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartHarvestOffer(Base):
    """Agro AI Harvest Circle: Upcoming harvest lot offered by verified farmers."""
    __tablename__ = 'mart_harvest_offers'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_seller_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    catalog_item_id = Column(String, ForeignKey('mart_catalog_items.id'), nullable=False)
    crop_name = Column(String(150), nullable=False)
    estimated_quantity = Column(Float, nullable=False)
    unit = Column(String(20), default='kg')
    target_harvest_start = Column(String(20), nullable=False) # YYYY-MM-DD
    target_harvest_end = Column(String(20), nullable=False)
    proposed_price_minor = Column(Integer, nullable=False)
    min_demand_threshold = Column(Float, default=10.0) # minimum aggregated kg to commit
    service_pincodes = Column(JSON, default=list) # e.g. ["560034", "571401"]
    status = Column(String(30), default='PROPOSED') # PROPOSED, THRESHOLD_REACHED, CONFIRMED, CANCELLED
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    seller = relationship('MartSellerProfile')
    catalog_item = relationship('MartCatalogItem')
    demands = relationship('MartHarvestDemand', back_populates='offer', cascade='all, delete-orphan')


class MartHarvestDemand(Base):
    """Customer expressed interest in an upcoming harvest lot."""
    __tablename__ = 'mart_harvest_demands'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    offer_id = Column(String, ForeignKey('mart_harvest_offers.id', ondelete='CASCADE'), nullable=False, index=True)
    customer_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    pincode = Column(String(10), nullable=False, index=True)
    quantity = Column(Float, nullable=False)
    contact_phone = Column(String(20), nullable=False)
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    offer = relationship('MartHarvestOffer', back_populates='demands')


class MartProductReview(Base):
    """Genuine verified post-purchase customer review (requires completed order)."""
    __tablename__ = 'mart_product_reviews'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    listing_id = Column(String, ForeignKey('mart_listings.id', ondelete='CASCADE'), nullable=False, index=True)
    customer_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    seller_id = Column(String, ForeignKey('mart_seller_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    rating = Column(Integer, nullable=False) # 1 to 5 stars
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    order = relationship('MartOrder')
    listing = relationship('MartListing')
    customer = relationship('User')
    seller = relationship('MartSellerProfile')


class MartSavedItem(Base):
    """Customer saved products / favorites wishlist."""
    __tablename__ = 'mart_saved_items'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    listing_id = Column(String, ForeignKey('mart_listings.id', ondelete='CASCADE'), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    listing = relationship('MartListing')
    user = relationship('User')


class MartBulkBuyingGroup(Base):
    """Community Bulk Buying: pooled neighborhood demand to unlock farm discounts."""
    __tablename__ = 'mart_bulk_buying_groups'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_seller_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    catalog_item_id = Column(String, ForeignKey('mart_catalog_items.id'), nullable=False)
    title = Column(String(150), nullable=False)
    target_pincode = Column(String(10), nullable=False, index=True)
    min_threshold_qty = Column(Float, nullable=False) # e.g. 50 kg
    current_committed_qty = Column(Float, default=0.0, nullable=False)
    unit = Column(String(20), default='kg')
    regular_price_minor = Column(Integer, nullable=False)
    group_price_minor = Column(Integer, nullable=False)
    status = Column(String(30), default='ACTIVE') # ACTIVE, THRESHOLD_MET, CLOSED, CANCELLED
    expires_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())

    seller = relationship('MartSellerProfile')
    catalog_item = relationship('MartCatalogItem')


# ── AGRO AI MART PHASE 1: MULTI-CATEGORY MARKETPLACE (sellers, products, approvals) ──
# Mirrors supabase/migrations/0018_agro_ai_mart_phase1.sql. Money is integer paise.
# History / approval / audit tables are insert-only (UPDATE/DELETE revoked + trigger in Postgres).

class MartIdCounter(Base):
    """Server-side sequence for human-readable IDs (AGRO-GEN-00001, AGRO-FERT-00001, AGRO-P-000001)."""
    __tablename__ = 'mart_id_counters'
    prefix = Column(String(20), primary_key=True)
    last_value = Column(Integer, default=0, nullable=False)


class MartSetting(Base):
    __tablename__ = 'mart_settings'
    key = Column(String(60), primary_key=True)
    value = Column(JSON, nullable=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartSeller(Base):
    __tablename__ = 'mart_sellers'
    __table_args__ = (
        CheckConstraint("seller_type IN ('general','fertilizer_only')", name='chk_mart_sellers_type'),
        CheckConstraint("status IN ('draft','submitted','under_review','needs_info','approved','rejected','suspended')",
                        name='chk_mart_sellers_status'),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_code = Column(String(20), unique=True, nullable=False, index=True)
    seller_type = Column(String(20), nullable=False)
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), unique=True, nullable=False, index=True)
    status = Column(String(20), default='draft', nullable=False, index=True)
    status_reason = Column(Text, nullable=True)

    legal_name = Column(String(150), nullable=False)
    business_name = Column(String(150), nullable=False)
    contact_name = Column(String(120), nullable=False)
    mobile_e164 = Column(String(16), unique=True, nullable=False)
    mobile_verified = Column(Boolean, default=False, nullable=False)
    email = Column(String(255), nullable=True)
    address_line = Column(String(255), nullable=False)
    village_city = Column(String(120), nullable=False)
    district = Column(String(80), nullable=False)
    state = Column(String(80), nullable=False)
    pincode = Column(String(6), nullable=False, index=True)

    gstin = Column(String(15), unique=True, nullable=True)
    pan_hash = Column(String(64), unique=True, nullable=True)   # HMAC; raw PAN never stored
    pan_last4 = Column(String(4), nullable=True)
    upi_hash = Column(String(64), unique=True, nullable=True)   # HMAC; raw UPI never stored
    upi_masked = Column(String(80), nullable=True)
    bank_account_last4 = Column(String(4), nullable=True)       # last 4 only (decision: ask before storing more)
    bank_ifsc = Column(String(11), nullable=True)
    bank_holder_name = Column(String(120), nullable=True)
    gateway_linked_account_id = Column(String(64), nullable=True)  # Phase 2: gateway split-settlement account (Super Admin)

    declarations = Column(JSON, nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    is_test = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartSellerStatusHistory(Base):
    __tablename__ = 'mart_seller_status_history'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=False)
    reason = Column(Text, nullable=True)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)  # seller | admin | system
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartSellerLicence(Base):
    __tablename__ = 'mart_seller_licences'
    __table_args__ = (UniqueConstraint('licence_type', 'licence_number', name='uq_mart_licence_type_number'),)
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    licence_type = Column(String(40), nullable=False)  # fertilizer_licence | seed_licence | pesticide_licence | fssai | other
    licence_number = Column(String(60), nullable=False)
    valid_until = Column(String(10), nullable=True)    # ISO date
    document_id = Column(String, nullable=True)
    status = Column(String(20), default='pending', nullable=False)  # pending | verified | rejected
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartSellerDocument(Base):
    __tablename__ = 'mart_seller_documents'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    doc_type = Column(String(40), nullable=False)
    storage_key = Column(String(300), nullable=False)
    content_type = Column(String(50), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    sha256 = Column(String(64), nullable=False)
    status = Column(String(20), default='pending', nullable=False)  # pending | verified | rejected
    reject_reason = Column(Text, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    uploaded_at = Column(DateTime(timezone=True), server_default=func.now())


class MartSellerCategory(Base):
    """Seller-category permission (approval #2). Enforced server-side and by a DB trigger."""
    __tablename__ = 'mart_seller_categories'
    __table_args__ = (
        UniqueConstraint('seller_id', 'category_id', name='uq_mart_seller_category'),
        CheckConstraint("status IN ('requested','approved','rejected','revoked')", name='chk_mart_seller_cat_status'),
    )
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    category_id = Column(String, ForeignKey('mart_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    status = Column(String(20), default='requested', nullable=False, index=True)
    reason = Column(Text, nullable=True)
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    decided_by = Column(String, nullable=True)
    decided_at = Column(DateTime(timezone=True), nullable=True)


class MartSellerCategoryHistory(Base):
    __tablename__ = 'mart_seller_category_history'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    seller_category_id = Column(String, ForeignKey('mart_seller_categories.id', ondelete='CASCADE'), nullable=False, index=True)
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=False)
    reason = Column(Text, nullable=True)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartProduct(Base):
    __tablename__ = 'mart_products'
    __table_args__ = (
        CheckConstraint("status IN ('draft','submitted','under_review','needs_changes','approved','rejected','suspended','archived')",
                        name='chk_mart_products_status'),
        CheckConstraint("source IN ('seller','admin')", name='chk_mart_products_source'),
        CheckConstraint("price_paise > 0", name='chk_mart_products_price'),
        CheckConstraint("mrp_paise IS NULL OR mrp_paise > 0", name='chk_mart_products_mrp'),
        CheckConstraint("stock_qty >= 0", name='chk_mart_products_stock'),
        Index('ix_mart_products_visible', 'status', 'is_active', 'category_id'),
    )
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_code = Column(String(20), unique=True, nullable=False, index=True)
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    category_id = Column(String, ForeignKey('mart_categories.id'), nullable=False, index=True)
    source = Column(String(10), nullable=False)
    created_by = Column(String, nullable=False)

    name = Column(String(150), nullable=False)
    brand = Column(String(100), nullable=True)
    description = Column(Text, nullable=True)
    unit = Column(String(20), nullable=False)
    pack_size = Column(String(40), nullable=True)
    attributes = Column(JSON, nullable=True)
    claims = Column(JSON, nullable=True)                  # ["organic", ...] — shown only if claims_verified
    claims_verified = Column(Boolean, default=False, nullable=False)

    price_paise = Column(Integer, nullable=False)
    mrp_paise = Column(Integer, nullable=True)
    mrp_verified = Column(Boolean, default=False, nullable=False)
    price_updated_at = Column(DateTime(timezone=True), server_default=func.now())
    stock_qty = Column(Integer, default=0, nullable=False)
    stock_updated_at = Column(DateTime(timezone=True), server_default=func.now())
    min_order_qty = Column(Integer, default=1, nullable=False)
    service_pincodes = Column(JSON, nullable=True)        # None/[] = India-wide listing; delivery checked in Phase 2

    status = Column(String(20), default='draft', nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False)
    photo_exception = Column(Boolean, default=False, nullable=False)  # Super Admin only
    review_reason = Column(Text, nullable=True)
    approved_by = Column(String, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    version = Column(Integer, default=1, nullable=False)
    is_test = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    seller = relationship('MartSeller')
    category = relationship('MartCategory')


class MartProductApproval(Base):
    __tablename__ = 'mart_product_approvals'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey('mart_products.id', ondelete='CASCADE'), nullable=False, index=True)
    product_version = Column(Integer, nullable=False)
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=False)
    decision = Column(String(30), nullable=False)
    checklist = Column(JSON, nullable=True)
    reason = Column(Text, nullable=True)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)
    actor_role = Column(String(30), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartProductPhoto(Base):
    __tablename__ = 'mart_product_photos'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey('mart_products.id', ondelete='CASCADE'), nullable=False, index=True)
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    position = Column(Integer, default=0, nullable=False)
    is_primary = Column(Boolean, default=False, nullable=False)
    status = Column(String(20), default='pending', nullable=False)  # pending | approved | rejected
    private_key = Column(String(300), nullable=False)
    public_key = Column(String(300), nullable=True)   # approved, re-encoded copy
    webp_key = Column(String(300), nullable=True)     # approved WebP variant
    content_type = Column(String(30), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    width = Column(Integer, nullable=True)
    height = Column(Integer, nullable=True)
    sha256 = Column(String(64), nullable=False)
    uploaded_by = Column(String, nullable=False)
    reject_reason = Column(Text, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartPriceHistory(Base):
    __tablename__ = 'mart_price_history'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey('mart_products.id', ondelete='CASCADE'), nullable=False, index=True)
    old_price_paise = Column(Integer, nullable=True)
    new_price_paise = Column(Integer, nullable=False)
    old_mrp_paise = Column(Integer, nullable=True)
    new_mrp_paise = Column(Integer, nullable=True)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)
    reason = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartInventoryHistory(Base):
    __tablename__ = 'mart_inventory_history'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    product_id = Column(String, ForeignKey('mart_products.id', ondelete='CASCADE'), nullable=False, index=True)
    old_qty = Column(Integer, nullable=True)
    new_qty = Column(Integer, nullable=False)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)
    reason = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartAuditLog(Base):
    """Insert-only audit trail for every Mart admin and seller action."""
    __tablename__ = 'mart_audit_log'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    actor_id = Column(String, nullable=True, index=True)
    actor_type = Column(String(20), nullable=False)   # admin | seller | system
    actor_role = Column(String(30), nullable=True)
    action = Column(String(80), nullable=False, index=True)
    entity = Column(String(40), nullable=False, index=True)
    entity_id = Column(String(64), nullable=True, index=True)
    details = Column(JSON, nullable=True)
    ip_address = Column(String(50), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


# ── AGRO AI MART PHASE 2: CART, CHECKOUT, ORDERS, PAYMENTS, DELIVERY, RETURNS, SUPPORT ──
# Mirrors supabase/migrations/0019_agro_ai_mart_phase2.sql. Separate from the produce Mart's mart_orders.

class MartServiceablePincode(Base):
    __tablename__ = 'mart_serviceable_pincodes'
    pincode = Column(String(6), primary_key=True)
    is_active = Column(Boolean, default=True, nullable=False)
    pod_enabled = Column(Boolean, default=False, nullable=False)
    delivery_fee_paise = Column(Integer, default=0, nullable=False)
    eta_days = Column(Integer, nullable=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartAddress(Base):
    __tablename__ = 'mart_addresses'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    phone_e164 = Column(String(16), nullable=False)
    line1 = Column(String(200), nullable=False)
    line2 = Column(String(200), nullable=True)
    landmark = Column(String(120), nullable=True)
    city = Column(String(120), nullable=False)
    district = Column(String(80), nullable=False)
    state = Column(String(80), nullable=False)
    pincode = Column(String(6), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartCart(Base):
    __tablename__ = 'mart_carts'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), unique=True, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartCartItem(Base):
    __tablename__ = 'mart_cart_items'
    __table_args__ = (UniqueConstraint('cart_id', 'product_id', name='uq_mart_cart_product'),
                      CheckConstraint('qty > 0', name='chk_mart_cart_qty'))
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    cart_id = Column(String, ForeignKey('mart_carts.id', ondelete='CASCADE'), nullable=False, index=True)
    product_id = Column(String, ForeignKey('mart_products.id', ondelete='CASCADE'), nullable=False)
    qty = Column(Integer, nullable=False)
    price_seen_paise = Column(Integer, nullable=False)   # price the customer saw; checkout refuses silent changes
    added_at = Column(DateTime(timezone=True), server_default=func.now())


class MartCustomerOrder(Base):
    __tablename__ = 'mart_customer_orders'
    __table_args__ = (
        CheckConstraint("status IN ('pending_payment','confirmed','accepted','packed','shipped','delivered','cancelled',"
                        "'expired','return_requested','returned')", name='chk_mart_co_status'),
        CheckConstraint("payment_method IN ('online','pod')", name='chk_mart_co_method'),
        CheckConstraint("total_paise > 0 AND items_total_paise > 0 AND commission_paise >= 0", name='chk_mart_co_amounts'),
    )
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_number = Column(String(20), unique=True, nullable=False, index=True)
    customer_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    seller_id = Column(String, ForeignKey('mart_sellers.id'), nullable=False, index=True)
    status = Column(String(20), default='pending_payment', nullable=False, index=True)
    payment_method = Column(String(10), nullable=False)
    # pending|paid|failed|refunded|partially_refunded|cod_pending|cod_collected|not_required
    payment_status = Column(String(20), default='pending', nullable=False)
    address = Column(JSON, nullable=False)          # snapshot
    delivery_pincode = Column(String(6), nullable=False)
    items_total_paise = Column(Integer, nullable=False)
    delivery_fee_paise = Column(Integer, default=0, nullable=False)
    total_paise = Column(Integer, nullable=False)
    gst_total_paise = Column(Integer, default=0, nullable=False)
    commission_bps = Column(Integer, default=0, nullable=False)
    commission_paise = Column(Integer, default=0, nullable=False)
    seller_payout_paise = Column(Integer, nullable=False)
    currency = Column(String(3), default='INR', nullable=False)
    idempotency_key = Column(String(80), nullable=True)
    reservation_expires_at = Column(DateTime(timezone=True), nullable=True)
    cancel_reason = Column(Text, nullable=True)
    cancelled_by = Column(String(20), nullable=True)
    return_reason = Column(Text, nullable=True)
    return_requested_at = Column(DateTime(timezone=True), nullable=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    is_test = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())

    seller = relationship('MartSeller')


class MartCustomerOrderItem(Base):
    __tablename__ = 'mart_customer_order_items'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    product_id = Column(String, ForeignKey('mart_products.id'), nullable=False)
    product_code = Column(String(20), nullable=False)
    category_id = Column(String, nullable=False)
    name = Column(String(150), nullable=False)
    brand = Column(String(100), nullable=True)
    unit = Column(String(20), nullable=False)
    pack_size = Column(String(40), nullable=True)
    qty = Column(Integer, nullable=False)
    unit_price_paise = Column(Integer, nullable=False)   # price snapshot (GST-inclusive)
    mrp_paise = Column(Integer, nullable=True)           # only if admin-verified at order time
    line_total_paise = Column(Integer, nullable=False)
    gst_rate_bps = Column(Integer, default=0, nullable=False)
    hsn_code = Column(String(10), nullable=True)
    taxable_paise = Column(Integer, nullable=False)
    tax_paise = Column(Integer, default=0, nullable=False)
    returns_allowed = Column(Boolean, default=False, nullable=False)
    return_window_hours = Column(Integer, default=0, nullable=False)


class MartStockReservation(Base):
    __tablename__ = 'mart_stock_reservations'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    product_id = Column(String, ForeignKey('mart_products.id'), nullable=False, index=True)
    qty = Column(Integer, nullable=False)
    status = Column(String(12), default='held', nullable=False, index=True)  # held | committed | released
    expires_at = Column(DateTime(timezone=True), nullable=True, index=True)
    released_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartOrderEvent(Base):
    """Insert-only order status history."""
    __tablename__ = 'mart_order_events'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=False)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)   # customer | seller | admin | system | gateway
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartIdempotencyKey(Base):
    __tablename__ = 'mart_idempotency_keys'
    __table_args__ = (UniqueConstraint('user_id', 'key', name='uq_mart_idem_user_key'),)
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False)
    key = Column(String(80), nullable=False)
    request_hash = Column(String(64), nullable=False)
    status_code = Column(Integer, nullable=True)     # null = in progress
    response = Column(JSON, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartPayment(Base):
    __tablename__ = 'mart_payments'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    provider = Column(String(20), nullable=False)
    gateway_order_id = Column(String(64), unique=True, nullable=True)
    gateway_payment_id = Column(String(64), unique=True, nullable=True)
    amount_paise = Column(Integer, nullable=False)
    currency = Column(String(3), default='INR', nullable=False)
    status = Column(String(20), default='created', nullable=False)  # created|captured|failed|amount_mismatch
    failure_reason = Column(String(300), nullable=True)
    transfers = Column(JSON, nullable=True)        # split-settlement instructions sent to the gateway
    refunded_paise = Column(Integer, default=0, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartPaymentEvent(Base):
    """Insert-only log of gateway webhooks (deduplicated by event id)."""
    __tablename__ = 'mart_payment_events'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    provider = Column(String(20), nullable=False)
    event_id = Column(String(100), unique=True, nullable=False)
    event_type = Column(String(60), nullable=False)
    payload_sha256 = Column(String(64), nullable=False)
    result = Column(String(200), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartRefund(Base):
    __tablename__ = 'mart_refunds'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    payment_id = Column(String, ForeignKey('mart_payments.id'), nullable=True)
    amount_paise = Column(Integer, nullable=False)
    reason = Column(String(300), nullable=True)
    status = Column(String(20), default='pending', nullable=False)  # requested|rejected|pending|processed|failed|manual_pending|manual_done
    gateway_refund_id = Column(String(64), unique=True, nullable=True)
    reference = Column(String(120), nullable=True)
    initiated_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartDelivery(Base):
    __tablename__ = 'mart_deliveries'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), unique=True, nullable=False)
    status = Column(String(20), default='pending', nullable=False)  # pending|packed|assigned|shipped|delivered|returned
    fulfilment_mode = Column(String(30), default='seller_delivery', nullable=False)  # seller_delivery|customer_pickup|agro_logistics
    courier = Column(String(80), nullable=True)
    tracking_number = Column(String(80), nullable=True)
    pickup_address = Column(JSON, nullable=True)
    dest_address = Column(JSON, nullable=True)
    total_weight_kg = Column(Float, nullable=True)
    recommended_vehicle_type = Column(String(60), nullable=True)
    assigned_vehicle_type = Column(String(60), nullable=True)
    assigned_driver_id = Column(String, nullable=True, index=True)
    assigned_driver_name = Column(String(120), nullable=True)
    logistics_trip_id = Column(String, nullable=True, index=True)
    proof_of_delivery_url = Column(String(500), nullable=True)
    pod_recipient_name = Column(String(120), nullable=True)
    pod_notes = Column(Text, nullable=True)
    pod_verified_at = Column(DateTime(timezone=True), nullable=True)
    shipped_at = Column(DateTime(timezone=True), nullable=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    cod_collected_paise = Column(Integer, nullable=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartInvoice(Base):
    __tablename__ = 'mart_invoices'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), unique=True, nullable=False)
    invoice_number = Column(String(40), unique=True, nullable=False)
    kind = Column(String(20), nullable=False)  # tax_invoice | bill_of_supply
    supply_type = Column(String(10), nullable=False)  # intra | inter
    seller = Column(JSON, nullable=False)
    buyer = Column(JSON, nullable=False)
    platform = Column(JSON, nullable=True)
    lines = Column(JSON, nullable=False)
    totals = Column(JSON, nullable=False)
    issued_at = Column(DateTime(timezone=True), server_default=func.now())


class MartSupportTicket(Base):
    __tablename__ = 'mart_support_tickets'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    ticket_number = Column(String(20), unique=True, nullable=False)
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='SET NULL'), nullable=True)
    topic = Column(String(20), nullable=False)   # order|payment|return|product|other
    subject = Column(String(150), nullable=False)
    status = Column(String(20), default='open', nullable=False, index=True)  # open|awaiting_customer|resolved|closed
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartSupportMessage(Base):
    """Insert-only ticket thread."""
    __tablename__ = 'mart_support_messages'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    ticket_id = Column(String, ForeignKey('mart_support_tickets.id', ondelete='CASCADE'), nullable=False, index=True)
    author_id = Column(String, nullable=True)
    author_type = Column(String(20), nullable=False)  # customer | admin
    body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartSellerSettlement(Base):
    """Seller settlement ledger per delivered/paid order. Never auto-paid without explicit admin approval."""
    __tablename__ = 'mart_seller_settlements'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    settlement_number = Column(String(30), unique=True, nullable=False)
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), unique=True, nullable=False, index=True)
    payment_id = Column(String, ForeignKey('mart_payments.id', ondelete='SET NULL'), nullable=True)
    payment_method = Column(String(12), nullable=False, default='online')  # online | pod
    gross_paise = Column(Integer, nullable=False)
    commission_paise = Column(Integer, nullable=False, default=0)
    tds_tcs_paise = Column(Integer, nullable=False, default=0)
    refund_deducted_paise = Column(Integer, nullable=False, default=0)
    net_payout_paise = Column(Integer, nullable=False)
    status = Column(String(24), default='pending_delivery', nullable=False, index=True)  # pending_delivery|eligible|approved|released|held|disputed|reversed|recorded_pod
    hold_reason = Column(Text, nullable=True)
    approved_by = Column(String, nullable=True)
    approved_at = Column(DateTime(timezone=True), nullable=True)
    released_by = Column(String, nullable=True)
    released_at = Column(DateTime(timezone=True), nullable=True)
    payout_reference = Column(String(120), nullable=True)
    notes = Column(Text, nullable=True)
    is_test = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartSettlementEvent(Base):
    """Insert-only settlement ledger audit history."""
    __tablename__ = 'mart_settlement_events'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    settlement_id = Column(String, ForeignKey('mart_seller_settlements.id', ondelete='CASCADE'), nullable=False, index=True)
    from_status = Column(String(24), nullable=True)
    to_status = Column(String(24), nullable=False)
    actor_id = Column(String, nullable=True)
    actor_type = Column(String(20), nullable=False)  # admin | system | gateway
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MartDispute(Base):
    """Order disputes and escalated refund/quality complaints."""
    __tablename__ = 'mart_disputes'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    dispute_number = Column(String(30), unique=True, nullable=False)
    order_id = Column(String, ForeignKey('mart_customer_orders.id', ondelete='CASCADE'), nullable=False, index=True)
    customer_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    seller_id = Column(String, ForeignKey('mart_sellers.id', ondelete='CASCADE'), nullable=False, index=True)
    ticket_id = Column(String, ForeignKey('mart_support_tickets.id', ondelete='SET NULL'), nullable=True)
    category = Column(String(30), nullable=False)  # damaged_goods|wrong_item|missing_item|quality_issue|delivery_delay|payment_dispute
    description = Column(Text, nullable=False)
    evidence_urls = Column(JSON, default=list)
    claimed_amount_paise = Column(Integer, nullable=False, default=0)
    approved_refund_paise = Column(Integer, nullable=True)
    status = Column(String(24), default='open', nullable=False, index=True)  # open|under_review|seller_responded|resolved_refund|resolved_rejected|closed
    seller_response = Column(Text, nullable=True)
    admin_resolution_notes = Column(Text, nullable=True)
    resolved_by = Column(String, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    refund_id = Column(String, ForeignKey('mart_refunds.id', ondelete='SET NULL'), nullable=True)
    is_test = Column(Boolean, default=False, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MartDisputeMessage(Base):
    """Insert-only dispute conversation thread."""
    __tablename__ = 'mart_dispute_messages'
    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    dispute_id = Column(String, ForeignKey('mart_disputes.id', ondelete='CASCADE'), nullable=False, index=True)
    author_id = Column(String, nullable=True)
    author_type = Column(String(20), nullable=False)  # customer | seller | admin
    body = Column(Text, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class ExcelImportJob(Base):
    """Tracks Excel/CSV spreadsheet uploads, validation previews, row-level errors, and publication workflow."""
    __tablename__ = 'excel_import_jobs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    filename = Column(String(255), nullable=False)
    file_type = Column(String(20), nullable=False) # csv, xlsx
    file_size_bytes = Column(Integer, default=0, nullable=False)
    target_dataset = Column(String(50), default='mandi_prices', nullable=False) # mandi_prices, mandi_markets, camp_registrations, advisories
    column_mapping = Column(JSON, default=dict)
    total_rows = Column(Integer, default=0, nullable=False)
    valid_rows_count = Column(Integer, default=0, nullable=False)
    invalid_rows_count = Column(Integer, default=0, nullable=False)
    duplicate_rows_count = Column(Integer, default=0, nullable=False)
    preview_rows = Column(JSON, default=list)
    error_rows = Column(JSON, default=list)
    status = Column(String(30), default='PENDING_REVIEW', nullable=False, index=True) # PENDING_REVIEW, APPROVED, PUBLISHED, REJECTED, ROLLED_BACK
    uploaded_by = Column(String, nullable=True)
    uploaded_by_role = Column(String(50), nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    published_by = Column(String, nullable=True)
    published_at = Column(DateTime(timezone=True), nullable=True)
    review_notes = Column(Text, nullable=True)
    published_record_ids = Column(JSON, default=list)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class ParentalConsent(Base):
    """Verifiable parental/guardian consent records for child (<9) and minor (9-17) accounts."""
    __tablename__ = 'parental_consents'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    child_user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    parent_contact = Column(String(255), nullable=False)
    parent_user_id = Column(String, nullable=True)
    consent_version = Column(String(20), nullable=False)
    status = Column(String(20), default='pending', nullable=False, index=True)  # pending | approved | rejected | withdrawn
    verification_method = Column(String(40), default='parent_otp_challenge', nullable=False)
    verification_code_hash = Column(String(128), nullable=False)
    failed_attempts = Column(Integer, default=0, nullable=False)
    purpose_summary = Column(Text, nullable=False)
    requested_at = Column(DateTime(timezone=True), server_default=func.now())
    responded_at = Column(DateTime(timezone=True), nullable=True)
    withdrawn_at = Column(DateTime(timezone=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=False)


class PrivacyConsentRecord(Base):
    """Granular cookie & privacy consent preferences (Essential locked on; Analytics/Marketing opt-in)."""
    __tablename__ = 'privacy_consent_records'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=True, index=True)
    subject_key = Column(String(128), nullable=False, index=True)
    essential = Column(Boolean, default=True, nullable=False)
    analytics = Column(Boolean, default=False, nullable=False)
    marketing = Column(Boolean, default=False, nullable=False)
    consent_version = Column(String(20), nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class PrivacyAuditLog(Base):
    """Append-only privacy & consent audit trail (stores no raw IP addresses)."""
    __tablename__ = 'privacy_audit_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    actor_user_id = Column(String, nullable=True, index=True)
    target_user_id = Column(String, nullable=True, index=True)
    event_type = Column(String(64), nullable=False, index=True)
    details = Column(JSON, default=dict)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LandParcel(Base):
    """Farmer's private multi-parcel land & crop record inside Agro AI (distinct from official Bhoomi/FRUITS)."""
    __tablename__ = 'land_parcels'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    farmer_name = Column(String(120), nullable=True)
    fruits_id = Column(String(64), nullable=True)
    state = Column(String(60), default='Karnataka', nullable=False)
    district = Column(String(80), nullable=False)
    taluk = Column(String(80), nullable=True)
    hobli = Column(String(80), nullable=True)
    village = Column(String(100), nullable=True)
    survey_number = Column(String(50), nullable=True)
    sub_survey_number = Column(String(30), nullable=True)
    rtc_reference = Column(String(80), nullable=True)
    total_acres = Column(Float, default=0.0, nullable=False)
    cultivable_acres = Column(Float, default=0.0, nullable=False)
    ownership_type = Column(String(30), default='owner', nullable=False)  # owner | joint | tenant
    irrigation_source = Column(String(40), default='rainfed', nullable=False)  # borewell | open_well | canal | rainfed
    soil_type = Column(String(50), nullable=True)
    soil_health_card_no = Column(String(64), nullable=True)
    current_crop = Column(String(80), nullable=True)
    crop_season = Column(String(30), default='Kharif', nullable=True)
    sowing_date = Column(String(20), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class LandDocument(Base):
    """Farmer-uploaded land/scheme document metadata (never labelled officially verified without authorized check)."""
    __tablename__ = 'land_documents'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    parcel_id = Column(String, ForeignKey('land_parcels.id', ondelete='SET NULL'), nullable=True)
    doc_type = Column(String(50), nullable=False)  # rtc_pahani | fruits_id | soil_health_card | ownership_record | crop_registration
    title = Column(String(150), nullable=False)
    verification_status = Column(String(40), default='uploaded', nullable=False)  # uploaded | awaiting_verification | verified_official | rejected
    notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class SchemeApplication(Base):
    """Farmer's application tracker (explicitly records farmer_updated status unless authorized API connected)."""
    __tablename__ = 'scheme_applications'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    parcel_id = Column(String, ForeignKey('land_parcels.id', ondelete='SET NULL'), nullable=True)
    scheme_slug = Column(String(100), nullable=False, index=True)
    scheme_title = Column(String(200), nullable=False)
    application_ref = Column(String(100), nullable=True)
    department = Column(String(150), nullable=True)
    applied_amount = Column(String(80), nullable=True)
    status = Column(String(40), default='preparing_documents', nullable=False)
    status_source = Column(String(40), default='farmer_updated', nullable=False)
    next_action = Column(String(255), nullable=True)
    follow_up_date = Column(String(20), nullable=True)
    official_portal_url = Column(String(300), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class PhoneOtpRecord(Base):
    """Database-backed OTP persistence across serverless and distributed instances."""
    __tablename__ = 'phone_otp_records'

    phone = Column(String(20), primary_key=True)
    otp_hash = Column(String(128), nullable=False)
    expires_at = Column(Float, nullable=False, index=True)
    last_sent_at = Column(Float, nullable=False)
    send_count = Column(Integer, default=1, nullable=False)
    window_start = Column(Float, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(Float, default=0.0, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class EmailOtpRecord(Base):
    """Database-backed 6-digit Email OTP persistence across serverless and distributed instances."""
    __tablename__ = 'email_otp_records'

    email = Column(String(255), primary_key=True)
    otp_hash = Column(String(128), nullable=False)
    expires_at = Column(Float, nullable=False, index=True)
    last_sent_at = Column(Float, nullable=False)
    send_count = Column(Integer, default=1, nullable=False)
    window_start = Column(Float, nullable=False)
    attempts = Column(Integer, default=0, nullable=False)
    locked_until = Column(Float, default=0.0, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class OtpProviderHealth(Base):
    """Real server-recorded SMS and Email OTP delivery telemetry and auto-expiring degraded state."""
    __tablename__ = 'otp_provider_health'

    channel = Column(String(20), primary_key=True)  # 'sms' | 'email'
    total_sends = Column(Integer, default=0, nullable=False)
    total_successes = Column(Integer, default=0, nullable=False)
    total_failures = Column(Integer, default=0, nullable=False)
    consecutive_failures = Column(Integer, default=0, nullable=False)
    degraded_until = Column(Float, default=0.0, nullable=False)
    last_error_code = Column(String(64), nullable=True)
    last_success_at = Column(DateTime(timezone=True), nullable=True)
    last_failure_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AgroGPTUsageLog(Base):
    """Per-request AgroGPT telemetry for cost, routing, latency and safety guard monitoring (no raw prompts/PII)."""
    __tablename__ = 'agrogpt_usage_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    request_id = Column(String(64), nullable=False, index=True)
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    task_category = Column(String(40), nullable=True)
    provider = Column(String(40), nullable=True)
    model = Column(String(80), nullable=True)
    source_tier = Column(String(40), nullable=False, default='llm')
    guard_flags = Column(JSON, default=list, nullable=False)
    latency_ms = Column(Integer, nullable=True)
    tokens_in = Column(Integer, default=0, nullable=False)
    tokens_out = Column(Integer, default=0, nullable=False)
    estimated_cost_usd = Column(Float, default=0.0, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class AgroGPTFeedback(Base):
    """Structured farmer feedback on AgroGPT responses for evaluation and quality review."""
    __tablename__ = 'agrogpt_feedback'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    message_id = Column(String, ForeignKey('agro_gpt_messages.id', ondelete='CASCADE'), nullable=False, index=True)
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    rating = Column(String(20), nullable=False)  # helpful | not_helpful
    reason_tag = Column(String(50), nullable=True)  # incorrect | not_relevant_to_crop | wrong_language | outdated | unsafe
    comment = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class KnowledgeSource(Base):
    """Verified agricultural knowledge source registry (ICAR, KVK, SAU, official labels)."""
    __tablename__ = 'knowledge_sources'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    title = Column(String(255), nullable=False)
    publisher = Column(String(180), nullable=False)
    source_url = Column(String(500), nullable=True)
    crop = Column(String(80), nullable=False, index=True)
    region = Column(String(120), nullable=False, default='Karnataka')
    language = Column(String(20), nullable=False, default='en')
    publication_date = Column(String(30), nullable=True)
    last_verified_date = Column(String(30), nullable=True)
    license_status = Column(String(60), nullable=False, default='link_and_summary_only')
    review_status = Column(String(30), nullable=False, default='draft', index=True)  # draft | under_review | approved | rejected
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    summary = Column(Text, nullable=True)
    version = Column(Integer, default=1, nullable=False)
    created_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class AdminDepartment(Base):
    """Departments for Level 2 Admin scoping (Mandi, Finance, AgroGPT, Weather, etc.)."""
    __tablename__ = 'admin_departments'

    slug = Column(String(50), primary_key=True)
    name = Column(String(120), nullable=False)
    description = Column(Text, nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AdminTeam(Base):
    """Teams inside departments managed by Level 3 Supervisors."""
    __tablename__ = 'admin_teams'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(120), nullable=False)
    department_slug = Column(String(50), ForeignKey('admin_departments.slug', ondelete='CASCADE'), nullable=False, index=True)
    supervisor_user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class FeatureChangeRequest(Base):
    """Department Admin requests for global feature shutdown/maintenance; only Super Admin can approve."""
    __tablename__ = 'feature_change_requests'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    feature_key = Column(String(50), nullable=False, index=True)
    requested_status = Column(String(30), nullable=False)
    reason = Column(Text, nullable=False)
    department_slug = Column(String(50), nullable=True)
    requested_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    status = Column(String(20), default='pending', nullable=False, index=True)  # pending | approved | rejected
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    review_notes = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DataSourceRegistry(Base):
    """Central registry of external agricultural, weather, market, AI and payment data providers."""
    __tablename__ = 'data_sources'

    key = Column(String(60), primary_key=True)
    provider_name = Column(String(150), nullable=False)
    provider_type = Column(String(50), nullable=False)  # govt_api | weather_api | llm_api | routing_api | payment_api | satellite_api
    department_slug = Column(String(50), nullable=False, index=True)
    endpoint_reference = Column(String(300), nullable=True)
    supported_modules = Column(JSON, default=list, nullable=False)
    priority = Column(Integer, default=1, nullable=False)
    freshness_threshold_hours = Column(Integer, default=24, nullable=False)
    is_enabled = Column(Boolean, default=True, nullable=False)
    last_retrieved_at = Column(DateTime(timezone=True), nullable=True)
    last_source_reporting_date = Column(String(40), nullable=True)
    last_status = Column(String(30), default='unverified', nullable=False)  # healthy | delayed | stale | unconfigured | failed
    last_error = Column(Text, nullable=True)
    updated_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DataSyncLog(Base):
    """Traceable history of every data source synchronization attempt."""
    __tablename__ = 'data_sync_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    source_key = Column(String(60), ForeignKey('data_sources.key', ondelete='CASCADE'), nullable=False, index=True)
    triggered_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    status = Column(String(30), nullable=False)  # success | no_new_data | unconfigured | failed
    records_fetched = Column(Integer, default=0, nullable=False)
    records_saved = Column(Integer, default=0, nullable=False)
    source_reporting_date = Column(String(40), nullable=True)
    error_message = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class DatasetRegistry(Base):
    """Versioned registry of uploaded agricultural datasets (CSV, XLSX, JSON, PDF, TXT, Image Datasets).
    Never trusted automatically: starts as `pending_review` (`unverified_upload`) until admin approval."""
    __tablename__ = 'dataset_registry'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    name = Column(String(200), nullable=False)
    slug = Column(String(120), nullable=False, index=True)
    version = Column(Integer, default=1, nullable=False)
    parent_dataset_id = Column(String, ForeignKey('dataset_registry.id', ondelete='SET NULL'), nullable=True)
    file_format = Column(String(30), nullable=False)  # csv | xlsx | json | pdf | txt | image_dataset
    subject = Column(String(60), nullable=False, default='general_agronomy', index=True)
    crop = Column(String(100), nullable=True, index=True)
    region = Column(String(120), nullable=False, default='India')
    language = Column(String(20), nullable=False, default='en')
    source_name = Column(String(200), nullable=True)
    publisher = Column(String(200), nullable=True)
    source_url = Column(String(500), nullable=True)
    original_publication_date = Column(String(40), nullable=True)
    trust_level = Column(String(40), nullable=False, default='unverified_upload')  # unverified_upload | community_curated | official_verified
    approval_status = Column(String(30), nullable=False, default='pending_review', index=True)  # pending_review | approved | rejected | deactivated | replaced
    ingestion_status = Column(String(30), nullable=False, default='parsed')  # parsed | indexed | failed
    total_records = Column(Integer, default=0, nullable=False)
    valid_records = Column(Integer, default=0, nullable=False)
    duplicate_records = Column(Integer, default=0, nullable=False)
    invalid_records = Column(Integer, default=0, nullable=False)
    conflict_records = Column(Integer, default=0, nullable=False)
    stale_records = Column(Integer, default=0, nullable=False)
    schema_summary = Column(JSON, default=dict, nullable=False)
    preview_rows = Column(JSON, default=list, nullable=False)
    staged_records = Column(JSON, default=list, nullable=False)
    validation_errors = Column(JSON, default=list, nullable=False)
    conflicts_detected = Column(JSON, default=list, nullable=False)
    review_notes = Column(Text, nullable=True)
    uploaded_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_by = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


class KnowledgeChunk(Base):
    """Structured + semantic RAG chunks indexed from approved datasets and verified KnowledgeSource entries."""
    __tablename__ = 'knowledge_chunks'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    dataset_id = Column(String, ForeignKey('dataset_registry.id', ondelete='CASCADE'), nullable=True, index=True)
    knowledge_source_id = Column(String, ForeignKey('knowledge_sources.id', ondelete='CASCADE'), nullable=True, index=True)
    title = Column(String(255), nullable=False)
    content = Column(Text, nullable=False)
    structured_payload = Column(JSON, default=dict, nullable=False)
    subject = Column(String(60), nullable=False, default='general_agronomy', index=True)
    crop = Column(String(80), nullable=True, index=True)
    disease = Column(String(120), nullable=True, index=True)
    state = Column(String(80), nullable=True, index=True)
    district = Column(String(80), nullable=True, index=True)
    season = Column(String(40), nullable=True)
    language = Column(String(20), nullable=False, default='en', index=True)
    source_name = Column(String(200), nullable=True)
    publisher = Column(String(200), nullable=True)
    source_url = Column(String(500), nullable=True)
    publication_date = Column(String(40), nullable=True)
    is_official = Column(Boolean, default=False, nullable=False)
    trust_score = Column(Float, default=0.65, nullable=False)
    embedding_vec = Column(JSON, default=list, nullable=False)
    content_hash = Column(String(64), nullable=False, index=True)
    is_active = Column(Boolean, default=True, nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class ExternalApiCallLog(Base):
    """Telemetry for centralized External API Integration Engine (schema validation, freshness, latency, errors)."""
    __tablename__ = 'external_api_call_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    provider_key = Column(String(60), nullable=False, index=True)
    endpoint_category = Column(String(40), nullable=False, index=True)
    http_status = Column(Integer, nullable=True)
    schema_valid = Column(Boolean, default=False, nullable=False)
    freshness_status = Column(String(30), nullable=False, default='UNAVAILABLE')
    latency_ms = Column(Integer, nullable=True)
    source_timestamp = Column(String(50), nullable=True)
    error_code = Column(String(80), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class EvidenceVerificationLog(Base):
    """Audit & telemetry record of evidence verification outcomes across AgroGPT and Leaf Diagnosis."""
    __tablename__ = 'evidence_verification_logs'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    channel = Column(String(30), nullable=False, index=True)  # agrogpt | leaf_diagnosis
    request_id = Column(String(64), nullable=True, index=True)
    crop = Column(String(80), nullable=True, index=True)
    subject = Column(String(60), nullable=True)
    evidence_status = Column(String(40), nullable=False, index=True)  # Verified | Partially verified | Conflicting information | Outdated | Unverified | Insufficient information
    chunks_retrieved = Column(Integer, default=0, nullable=False)
    official_sources_count = Column(Integer, default=0, nullable=False)
    dataset_sources_count = Column(Integer, default=0, nullable=False)
    api_sources_count = Column(Integer, default=0, nullable=False)
    conflict_count = Column(Integer, default=0, nullable=False)
    stale_count = Column(Integer, default=0, nullable=False)
    latency_ms = Column(Integer, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class ContactSubmission(Base):
    """Stores public contact form enquiries with verified tracking references,
    lifecycle statuses, spam filtering, and internal administration history."""
    __tablename__ = 'contact_submissions'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    submission_reference = Column(String(32), unique=True, nullable=False, index=True)
    full_name = Column(String(150), nullable=False)
    email = Column(String(255), nullable=False, index=True)
    phone = Column(String(30), nullable=True)
    organization = Column(String(150), nullable=True)
    enquiry_category = Column(String(50), nullable=False, index=True)
    subject = Column(String(255), nullable=False)
    message = Column(Text, nullable=False)
    privacy_consent = Column(Boolean, default=True, nullable=False)
    status = Column(String(30), default='new', nullable=False, index=True)  # new | open | in_progress | responded | resolved | spam
    priority = Column(String(20), default='medium', nullable=False)  # low | medium | high | urgent
    assigned_admin_id = Column(String, ForeignKey('admin_users.id', ondelete='SET NULL'), nullable=True)
    internal_notes = Column(JSON, default=list, nullable=False)
    response_history = Column(JSON, default=list, nullable=False)
    email_notification_sent = Column(Boolean, default=False, nullable=False)
    email_delivery_status = Column(String(50), default='pending', nullable=False)
    source = Column(String(50), default='web_contact_page', nullable=False)
    client_ip = Column(String(50), nullable=True)
    user_agent = Column(String(255), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), onupdate=func.now())


# ─── Driver Partner Network (Phase 1: registration & verification) ─────────────
# Mirrors supabase/migrations/0011_driver_network.sql. Statuses are validated in code
# and by CHECK constraints in Postgres. List-valued columns use JSON (jsonb in Postgres).

DRIVER_PROFILE_STATUSES = ("draft", "submitted", "under_review", "needs_info", "approved", "rejected", "suspended")
DRIVER_ITEM_STATUSES = ("pending", "approved", "rejected")


class DriverProfile(Base):
    __tablename__ = 'driver_profiles'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, unique=True, index=True)
    full_name = Column(String(120), nullable=True)
    phone = Column(String(15), nullable=True, index=True)          # E.164 +91XXXXXXXXXX
    phone_verified = Column(Boolean, default=False, nullable=False)
    alt_phone = Column(String(15), nullable=True)
    date_of_birth = Column(DateTime(timezone=False), nullable=True)
    gender = Column(String(20), nullable=True)
    photo_document_id = Column(String, nullable=True)
    address_line = Column(String(300), nullable=True)
    village_or_area = Column(String(120), nullable=True)
    district = Column(String(80), nullable=True, index=True)
    state = Column(String(80), nullable=True)
    pincode = Column(String(6), nullable=True, index=True)
    languages = Column(JSON, default=list)
    experience_years = Column(Integer, nullable=True)
    aadhaar_last4 = Column(String(4), nullable=True)                # optional; full Aadhaar is never stored
    licence_number = Column(String(30), nullable=True, index=True)  # normalised, no spaces
    licence_class = Column(JSON, default=list)                      # ["LMV","HMV","MCWG","TRANS"]
    licence_expiry = Column(DateTime(timezone=False), nullable=True)
    status = Column(String(20), default='draft', nullable=False, index=True)
    status_reason = Column(Text, nullable=True)                     # shown to driver
    internal_notes = Column(JSON, default=list)                     # admin only, never returned to driver
    risk_flags = Column(JSON, default=list)                         # admin only (duplicates etc.)
    submitted_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    reviewed_by = Column(String, nullable=True)
    terms_accepted_at = Column(DateTime(timezone=True), nullable=True)
    consent_version = Column(String(20), nullable=True)
    background_check_consent = Column(Boolean, default=False, nullable=False)
    application_ref = Column(String(20), nullable=True, unique=True, index=True)  # AGL-YYYY-XXXXXXXX, set at first submit
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DriverVehicle(Base):
    __tablename__ = 'driver_vehicles'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    vehicle_type = Column(String(40), nullable=False, index=True)
    registration_number = Column(String(12), nullable=False, index=True)  # normalised e.g. KA01AB1234; duplicates are flagged, not blocked
    make_model = Column(String(80), nullable=True)
    year = Column(Integer, nullable=True)
    capacity_kg = Column(Integer, nullable=True)
    body_type = Column(String(20), nullable=True)                   # open | closed | refrigerated | tipper
    has_refrigeration = Column(Boolean, default=False, nullable=False)
    insurance_expiry = Column(DateTime(timezone=False), nullable=True)
    fitness_expiry = Column(DateTime(timezone=False), nullable=True)
    permit_expiry = Column(DateTime(timezone=False), nullable=True)
    status = Column(String(20), default='pending', nullable=False)
    status_reason = Column(Text, nullable=True)
    reviewed_by = Column(String, nullable=True)
    reviewed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DriverKycDocument(Base):
    """One uploaded file. Vehicle documents carry vehicle_id. Files live in a PRIVATE store;
    storage_key is never a public URL."""
    __tablename__ = 'driver_kyc_documents'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    vehicle_id = Column(String, ForeignKey('driver_vehicles.id', ondelete='CASCADE'), nullable=True, index=True)
    doc_type = Column(String(30), nullable=False, index=True)
    side = Column(String(10), nullable=True)                        # front | back | side
    masked_number = Column(String(30), nullable=True)               # e.g. XXXXXXXX1234, never a full Aadhaar
    storage_key = Column(String(300), nullable=False)
    content_type = Column(String(40), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    expiry_date = Column(DateTime(timezone=False), nullable=True)
    status = Column(String(20), default='pending', nullable=False)
    verified_by = Column(String, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    rejection_reason = Column(Text, nullable=True)
    expiry_notified_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DriverBankDetail(Base):
    """Phase 1 stores NO full account number (decision 2026-11-30): last 4 + IFSC or UPI only."""
    __tablename__ = 'driver_bank_details'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, unique=True)
    account_holder_name = Column(String(120), nullable=True)
    upi_id = Column(String(80), nullable=True)
    ifsc = Column(String(11), nullable=True)
    account_last4 = Column(String(4), nullable=True)
    verified = Column(Boolean, default=False, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class DriverServiceArea(Base):
    __tablename__ = 'driver_service_areas'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    state = Column(String(80), nullable=False)
    district = Column(String(80), nullable=False, index=True)
    pincodes = Column(JSON, default=list)
    accepts_intercity = Column(Boolean, default=False, nullable=False)
    max_km_per_trip = Column(Integer, nullable=True)


class DriverGoodsType(Base):
    __tablename__ = 'driver_goods_types'
    __table_args__ = (UniqueConstraint('driver_id', 'goods_type', name='uq_driver_goods_type'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    driver_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    goods_type = Column(String(30), nullable=False)


class DriverAvailability(Base):
    """Phase 2 placeholder: only approved drivers may ever be set online."""
    __tablename__ = 'driver_availability'

    driver_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), primary_key=True)
    is_online = Column(Boolean, default=False, nullable=False)
    last_seen_at = Column(DateTime(timezone=True), nullable=True)
    last_lat = Column(Float, nullable=True)
    last_lng = Column(Float, nullable=True)


class DriverNotification(Base):
    """In-app notifications for drivers (status changes, expiry reminders)."""
    __tablename__ = 'driver_notifications'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    kind = Column(String(40), nullable=False)
    title = Column(String(150), nullable=False)
    body = Column(Text, nullable=True)
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LogisticsWaitlist(Base):
    __tablename__ = 'logistics_waitlist'
    __table_args__ = (UniqueConstraint('phone', 'wants', name='uq_waitlist_phone_wants'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    name = Column(String(120), nullable=True)
    phone = Column(String(15), nullable=False)
    district = Column(String(80), nullable=True)
    state = Column(String(80), nullable=True)
    wants = Column(String(20), nullable=False)                      # driver | farmer_booking
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class DriverSubmissionAttempt(Base):
    """Durable per-user counter for the 5-submissions-per-day limit (serverless-safe)."""
    __tablename__ = 'driver_submission_attempts'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class DriverVehicleType(Base):
    """Admin-editable lookup of vehicle types (seeded by migration 0011 / on first use)."""
    __tablename__ = 'driver_vehicle_types'

    key = Column(String(40), primary_key=True)
    label = Column(String(80), nullable=False)
    requires_fitness = Column(Boolean, default=True, nullable=False)
    requires_permit = Column(Boolean, default=True, nullable=False)
    sort_order = Column(Integer, default=100, nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)


class UserRoleGrant(Base):
    """Server-granted roles (farmer, driver, admin, support). Never writable from client code;
    SQL has_role(uid, role) reads this table. A user may hold several roles (farmer + driver)."""
    __tablename__ = 'user_roles'
    __table_args__ = (UniqueConstraint('user_id', 'role', name='uq_user_roles_user_role'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    role = Column(String(20), nullable=False)
    granted_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ── LOGISTICS MAPS, APP-ONLY ACCESS & API SECURITY (PHASE A) ──────

class FarmBoundary(Base):
    """A farm outline drawn by its owner. Not a land record."""
    __tablename__ = 'farm_boundaries'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, index=True)
    farm_ref = Column(String(64), nullable=True)  # the farm's id in whichever store holds the profile
    name = Column(String(80), nullable=False)
    points = Column(JSON, nullable=False)  # [[lat, lng], ...]
    area_m2 = Column(Float, nullable=False)
    consent_version = Column(String(40), nullable=False)
    consented_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class FarmGatePin(Base):
    """User-owned farm-gate GPS pins (India bounding box validated)."""
    __tablename__ = 'farm_gate_pins'
    __table_args__ = (
        CheckConstraint('lat >= 6.5 AND lat <= 37.6', name='chk_farm_gate_lat_india'),
        CheckConstraint('lng >= 68.0 AND lng <= 97.5', name='chk_farm_gate_lng_india'),
    )

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=False, index=True)
    label = Column(String(120), nullable=False)
    lat = Column(Float, nullable=False)
    lng = Column(Float, nullable=False)
    photo_url = Column(String(500), nullable=True)
    access_notes = Column(Text, nullable=True)
    verified_by_driver = Column(Boolean, default=False, nullable=False)
    verified_by_driver_id = Column(String, nullable=True)
    verified_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LogisticsLocation(Base):
    """Multi-point pickup and delivery locations for logistics trips."""
    __tablename__ = 'logistics_locations'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    trip_id = Column(String, nullable=False, index=True)
    point_type = Column(String(20), nullable=False)  # pickup | delivery
    sequence_order = Column(Integer, default=1, nullable=False)
    farm_pin_id = Column(String, ForeignKey('farm_gate_pins.id', ondelete='SET NULL'), nullable=True)
    address = Column(Text, nullable=False)
    lat = Column(Float, nullable=True)
    lng = Column(Float, nullable=True)
    contact_name = Column(String(120), nullable=True)
    contact_phone = Column(String(30), nullable=True)
    access_notes = Column(Text, nullable=True)
    time_window_start = Column(DateTime(timezone=True), nullable=True)
    time_window_end = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class TripLocationConsent(Base):
    """Explicit foreground-only driver location sharing consent per trip."""
    __tablename__ = 'trip_location_consents'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    trip_id = Column(String, nullable=False, unique=True, index=True)
    driver_id = Column(String, nullable=False, index=True)
    consent_granted = Column(Boolean, default=False, nullable=False)
    sharing_active = Column(Boolean, default=False, nullable=False)
    granted_at = Column(DateTime(timezone=True), nullable=True)
    stopped_at = Column(DateTime(timezone=True), nullable=True)
    retention_expires_at = Column(DateTime(timezone=True), nullable=True)


class ApiRateLimit(Base):
    """Shared atomic rate-limit counter table."""
    __tablename__ = 'api_rate_limits'

    bucket_key = Column(String(200), primary_key=True)
    window_start = Column(DateTime(timezone=True), nullable=False)
    hit_count = Column(Integer, default=1, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class RateLimitViolation(Base):
    """Audit log of rate-limit / auth / abuse violations."""
    __tablename__ = 'rate_limit_violations'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=True, index=True)
    ip_address = Column(String(64), nullable=True, index=True)
    endpoint = Column(String(200), nullable=False)
    status_code = Column(Integer, nullable=False)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class AbuseBlock(Base):
    """Temporary blocks on abusive users, IPs, or devices."""
    __tablename__ = 'abuse_blocks'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    subject_key = Column(String(200), nullable=False, unique=True, index=True)
    subject_type = Column(String(20), nullable=False)  # user | ip | device
    reason = Column(Text, nullable=False)
    blocked_until = Column(DateTime(timezone=True), nullable=False)
    is_active = Column(Boolean, default=True, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class MapUsageCounter(Base):
    """Daily and monthly paid map API usage & cost counters."""
    __tablename__ = 'map_usage_counters'
    __table_args__ = (UniqueConstraint('period_key', 'period_type', 'sku', name='uq_map_usage_period_sku'),)

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    period_key = Column(String(20), nullable=False, index=True)
    period_type = Column(String(10), nullable=False)  # daily | monthly
    sku = Column(String(60), nullable=False)
    call_count = Column(Integer, default=0, nullable=False)
    estimated_cost_inr = Column(Float, default=0.0, nullable=False)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class MapBudgetConfig(Base):
    """Super Admin configurable daily/monthly map API budget caps and provider status."""
    __tablename__ = 'map_budget_config'

    id = Column(String, primary_key=True, default='default')
    daily_budget_inr = Column(Float, default=250.0, nullable=False)
    monthly_budget_inr = Column(Float, default=5000.0, nullable=False)
    hard_stop_active = Column(Boolean, default=False, nullable=False)
    last_provider_error = Column(Text, nullable=True)
    last_provider_request_id = Column(String(150), nullable=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AppFeatureConfig(Base):
    """Per-feature web/app access mode & Play Store listing config (Super Admin only)."""
    __tablename__ = 'app_feature_configs'

    feature_key = Column(String(60), primary_key=True)
    enabled_globally = Column(Boolean, default=True, nullable=False)
    web_mode = Column(String(30), default='full', nullable=False)  # full | preview_app_required
    app_mode = Column(String(20), default='full', nullable=False)  # full | disabled
    play_store_url = Column(String(500), default='', nullable=False)
    android_package_id = Column(String(120), default='com.agroai.kisan', nullable=False)
    play_listing_verified = Column(Boolean, default=False, nullable=False)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class AppLaunchWaitlist(Base):
    """Stores 'Notify me at launch' signups when Play Store listing is not yet published."""
    __tablename__ = 'app_launch_waitlist'

    id = Column(String, primary_key=True, default=lambda: str(uuid.uuid4()))
    user_id = Column(String, nullable=True, index=True)
    email = Column(String(200), nullable=True)
    phone = Column(String(30), nullable=True)
    feature_key = Column(String(60), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


# ── LOGISTICS CORE (build plan Phase 1) ─────────────────────────────────────────
# Built on approved Driver Network drivers (driver_profiles). Money is stored in paise (integers).
# Fare and fee tables start EMPTY: the owner fills them in the admin panel under maker-checker.

def _uuid() -> str:
    return str(uuid.uuid4())


class LgVehicleFare(Base):
    """Fare rules per vehicle type (admin-managed under maker-checker). Never shown as a rupee quote to farmers
    until road distance is available, unless the Super Admin turns on the labelled approximate test mode."""
    __tablename__ = 'lg_vehicle_fares'

    vehicle_type = Column(String(40), primary_key=True)
    base_fare_paise = Column(Integer, nullable=False, default=0)
    per_km_paise = Column(Integer, nullable=False, default=0)
    km_slabs = Column(JSON, default=list)              # [{"up_to_km": 10, "per_km_paise": 3000}, ...]
    per_quintal_paise = Column(Integer, nullable=False, default=0)
    free_wait_minutes = Column(Integer, nullable=False, default=0)
    wait_per_minute_paise = Column(Integer, nullable=False, default=0)
    loading_paise = Column(Integer, nullable=False, default=0)
    unloading_paise = Column(Integer, nullable=False, default=0)
    night_percent = Column(Integer, nullable=False, default=0)
    rough_road_paise = Column(Integer, nullable=False, default=0)
    minimum_fare_paise = Column(Integer, nullable=False, default=0)
    rounding_paise = Column(Integer, nullable=False, default=100)
    platform_fee_paise = Column(Integer, nullable=False, default=0)   # internal; never shown to farmers
    is_active = Column(Boolean, nullable=False, default=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LgVillageFee(Base):
    """Village pre-booking fee table. One row per village/area; a row with village='*' is the district default
    and state='*' district='*' village='*' is the global default for unlisted villages."""
    __tablename__ = 'lg_village_fees'
    __table_args__ = (UniqueConstraint('state', 'district', 'village', name='uq_lg_village_fee'),)

    id = Column(String, primary_key=True, default=_uuid)
    state = Column(String(80), nullable=False)
    district = Column(String(80), nullable=False)
    village = Column(String(120), nullable=False)
    fee_paise = Column(Integer, nullable=True)       # NULL = listed village that uses the distance slabs; a value = fixed fee (override)
    taluk = Column(String(80), nullable=True)
    active = Column(Boolean, nullable=False, default=True)
    effective_from = Column(DateTime(timezone=True), nullable=True)
    updated_by = Column(String, nullable=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LgFeeSlab(Base):
    """Booking confirmation fee by distance. Each published table is a new VERSION; rows are never edited.
    Whole-km ranges: from_km..to_km inclusive. The last row has to_km NULL (open) or a step per further 10 km."""
    __tablename__ = 'lg_fee_slabs'

    id = Column(String, primary_key=True, default=_uuid)
    version = Column(Integer, nullable=False, index=True)
    from_km = Column(Integer, nullable=False)
    to_km = Column(Integer, nullable=True)
    fee_paise = Column(Integer, nullable=False)
    step_paise = Column(Integer, nullable=True)       # added per further 10 km beyond to_km (last row only)
    active = Column(Boolean, nullable=False, default=True)   # False once a published version is reverted
    effective_from = Column(DateTime(timezone=True), nullable=False)
    created_by = Column(String, nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LgFeeLedger(Base):
    """Append-only record of every booking-fee receipt and refund. Rows are never updated or deleted."""
    __tablename__ = 'lg_fee_ledger'

    id = Column(String, primary_key=True, default=_uuid)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='SET NULL'), nullable=True, index=True)
    kind = Column(String(12), nullable=False)          # receipt | refund
    amount_paise = Column(Integer, nullable=False)     # receipt positive, refund negative (a reversing entry)
    reference = Column(String(80), nullable=True)
    reverses_id = Column(String, nullable=True)        # the receipt a refund reverses
    recorded_by = Column(String, nullable=False)
    approved_by = Column(String, nullable=True)        # Super Admin, required for a refund
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


@event.listens_for(LgFeeLedger, "before_update")
def _fee_ledger_no_update(mapper, connection, target):
    raise ValueError("The fee ledger is append-only: entries cannot be changed.")


@event.listens_for(LgFeeLedger, "before_delete")
def _fee_ledger_no_delete(mapper, connection, target):
    raise ValueError("The fee ledger is append-only: entries cannot be deleted.")


class LgCustomerContact(Base):
    """A farmer booked by staff over the phone (may have no smartphone). Consent method is recorded."""
    __tablename__ = 'lg_customer_contacts'

    id = Column(String, primary_key=True, default=_uuid)
    phone = Column(String(15), nullable=False, index=True)
    name = Column(String(120), nullable=False)
    village = Column(String(120), nullable=True)
    district = Column(String(80), nullable=True)
    state = Column(String(80), nullable=True)
    user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    consent_method = Column(String(30), nullable=False)       # phone_call_verbal | written | in_app
    consent_text = Column(String(400), nullable=False)
    consent_recorded_by = Column(String, nullable=False)
    consent_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LgBooking(Base):
    __tablename__ = 'lg_bookings'

    id = Column(String, primary_key=True, default=_uuid)
    ref = Column(String(20), nullable=False, unique=True, index=True)
    channel = Column(String(10), nullable=False)              # app | staff
    farmer_user_id = Column(String, ForeignKey('users.id', ondelete='SET NULL'), nullable=True, index=True)
    contact_id = Column(String, ForeignKey('lg_customer_contacts.id', ondelete='SET NULL'), nullable=True, index=True)
    created_by = Column(String, nullable=False)
    status = Column(String(20), nullable=False, default='awaiting_fee', index=True)
    # pickup: village-first (farms rarely have street addresses)
    pickup_village = Column(String(120), nullable=False)
    pickup_taluk = Column(String(80), nullable=True)
    pickup_district = Column(String(80), nullable=False, index=True)
    pickup_state = Column(String(80), nullable=False)
    pickup_pincode = Column(String(6), nullable=True)
    pickup_landmark = Column(String(200), nullable=True)
    pickup_lat = Column(Float, nullable=True)
    pickup_lng = Column(Float, nullable=True)
    drop_name = Column(String(160), nullable=False)
    drop_address = Column(String(300), nullable=True)
    drop_district = Column(String(80), nullable=True)
    drop_lat = Column(Float, nullable=True)
    drop_lng = Column(Float, nullable=True)
    goods = Column(String(120), nullable=False)
    weight_kg = Column(Integer, nullable=False)
    vehicle_type = Column(String(40), nullable=False, index=True)
    pickup_window_start = Column(DateTime(timezone=True), nullable=True)
    pickup_window_end = Column(DateTime(timezone=True), nullable=True)
    perishable = Column(Boolean, nullable=False, default=False)
    notes = Column(String(500), nullable=True)
    payment_method = Column(String(4), nullable=True)          # cash | upi, paid to the driver (0026)
    pickup_contact = Column(String(120), nullable=True)
    drop_contact = Column(String(120), nullable=True)
    # pre-booking fee (separate line, added once)
    prebooking_fee_paise = Column(Integer, nullable=False, default=0)
    fee_status = Column(String(24), nullable=False, default='pending')   # pending|paid_online|received_offline|collect_by_driver|collected_by_driver|refunded|kept|waived
    fee_receipt_ref = Column(String(80), nullable=True)
    fee_recorded_by = Column(String, nullable=True)
    fee_recorded_at = Column(DateTime(timezone=True), nullable=True)
    # quote and rate lock
    distance_km = Column(Float, nullable=True)                 # entered by hand (no maps in this build)
    distance_source = Column(String(10), nullable=True)        # typed | staff | routing
    fee_rule_type = Column(String(10), nullable=True)          # slab | village | staff  (locked when the booking is made)
    fee_rule_id = Column(String, nullable=True)
    fee_distance_km = Column(Integer, nullable=True)           # whole km used to pick the slab (rounded up)
    fee_gst_paise = Column(Integer, nullable=False, default=0)
    refund_due_paise = Column(Integer, nullable=False, default=0)
    discount_paise = Column(Integer, nullable=False, default=0, server_default="0")   # first-bookings offer (0031)
    quote = Column(JSON, nullable=True)                        # approximate fare snapshot incl. rules used
    agreed_rate_paise = Column(Integer, nullable=True)
    rate_proposed_by = Column(String, nullable=True)
    rate_locked_at = Column(DateTime(timezone=True), nullable=True)
    rate_locked_by = Column(String, nullable=True)
    rate_locked_via = Column(String(20), nullable=True)        # farmer_app | staff_phone
    rate_flagged = Column(Boolean, nullable=False, default=False)
    # dispatch
    driver_profile_id = Column(String, ForeignKey('driver_profiles.id', ondelete='SET NULL'), nullable=True, index=True)
    driver_vehicle_id = Column(String, ForeignKey('driver_vehicles.id', ondelete='SET NULL'), nullable=True)
    dispatch_wave = Column(Integer, nullable=False, default=0)
    wave_expires_at = Column(DateTime(timezone=True), nullable=True)
    assigned_at = Column(DateTime(timezone=True), nullable=True)
    assigned_by = Column(String, nullable=True)               # 'dispatch' or a staff user id
    # PINs: hashed for checking, encrypted so the farmer/staff can see them; never sent to the driver
    pickup_pin_hash = Column(String(64), nullable=True)
    pickup_pin_enc = Column(Text, nullable=True)
    pickup_pin_used_at = Column(DateTime(timezone=True), nullable=True)
    pickup_pin_attempts = Column(Integer, nullable=False, default=0)
    drop_pin_hash = Column(String(64), nullable=True)
    drop_pin_enc = Column(Text, nullable=True)
    drop_pin_used_at = Column(DateTime(timezone=True), nullable=True)
    drop_pin_attempts = Column(Integer, nullable=False, default=0)
    # trip milestones
    arrived_at = Column(DateTime(timezone=True), nullable=True)
    started_at = Column(DateTime(timezone=True), nullable=True)
    delivered_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    # fare paid farmer -> driver directly (cash/UPI)
    fare_received_paise = Column(Integer, nullable=True)
    fare_method = Column(String(10), nullable=True)            # cash | upi
    fare_received_at = Column(DateTime(timezone=True), nullable=True)
    fare_confirmed_by_farmer_at = Column(DateTime(timezone=True), nullable=True)
    # cancellation
    cancelled_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_by_role = Column(String(20), nullable=True)      # farmer | driver | staff | system
    cancel_kind = Column(String(30), nullable=True)            # farmer_cancel | driver_cancel | farmer_no_show | driver_no_show | admin_cancel
    cancel_reason = Column(String(500), nullable=True)
    # safety
    share_token = Column(String(48), nullable=True, unique=True)
    share_expires_at = Column(DateTime(timezone=True), nullable=True)
    sos_at = Column(DateTime(timezone=True), nullable=True)
    needs_review = Column(Boolean, nullable=False, default=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
    updated_at = Column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now())


class LgDispatchOffer(Base):
    __tablename__ = 'lg_dispatch_offers'
    __table_args__ = (UniqueConstraint('booking_id', 'driver_profile_id', name='uq_lg_offer_driver'),)

    id = Column(String, primary_key=True, default=_uuid)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=False, index=True)
    driver_profile_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    driver_vehicle_id = Column(String, nullable=True)
    wave = Column(Integer, nullable=False)
    distance_km = Column(Float, nullable=True)                 # straight-line, approximate
    status = Column(String(12), nullable=False, default='offered', index=True)  # offered|accepted|declined|expired|lost|withdrawn
    offered_at = Column(DateTime(timezone=True), server_default=func.now())
    expires_at = Column(DateTime(timezone=True), nullable=False)
    responded_at = Column(DateTime(timezone=True), nullable=True)


class LgTripEvent(Base):
    """Append-only trip history. client_event_id makes offline sync idempotent."""
    __tablename__ = 'lg_trip_events'

    id = Column(String, primary_key=True, default=_uuid)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=False, index=True)
    kind = Column(String(40), nullable=False)
    from_status = Column(String(20), nullable=True)
    to_status = Column(String(20), nullable=True)
    actor_id = Column(String, nullable=True)
    actor_role = Column(String(20), nullable=False)
    data = Column(JSON, default=dict)
    client_event_id = Column(String(64), nullable=True, unique=True)
    happened_at = Column(DateTime(timezone=True), nullable=True)   # device time for offline events
    offline = Column(Boolean, nullable=False, default=False)
    flagged = Column(Boolean, nullable=False, default=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class LgTripPhoto(Base):
    __tablename__ = 'lg_trip_photos'

    id = Column(String, primary_key=True, default=_uuid)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=False, index=True)
    kind = Column(String(20), nullable=False)                  # load | delivery | weighbridge | gate | damage
    storage_key = Column(String(300), nullable=False)
    sha256 = Column(String(64), nullable=False)
    size_bytes = Column(Integer, nullable=False)
    uploaded_by = Column(String, nullable=False)
    taken_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LgLedgerEntry(Base):
    """Driver balance with Agro AI. Positive = driver owes Agro AI (e.g. a pre-booking fee the driver collected)."""
    __tablename__ = 'lg_ledger'

    id = Column(String, primary_key=True, default=_uuid)
    driver_profile_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), nullable=False, index=True)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='SET NULL'), nullable=True, index=True)
    kind = Column(String(30), nullable=False)                  # fee_collected | settlement | adjustment
    amount_paise = Column(Integer, nullable=False)
    reference = Column(String(80), nullable=True)
    note = Column(String(300), nullable=True)
    recorded_by = Column(String, nullable=False)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class LgDriverStanding(Base):
    """Reliability score, block state and appeals for a driver."""
    __tablename__ = 'lg_driver_standing'

    driver_profile_id = Column(String, ForeignKey('driver_profiles.id', ondelete='CASCADE'), primary_key=True)
    reliability_points = Column(Integer, nullable=False, default=0)   # penalties (cancellations, no-shows)
    completed_trips = Column(Integer, nullable=False, default=0)
    cancelled_trips = Column(Integer, nullable=False, default=0)
    rating_sum = Column(Integer, nullable=False, default=0)
    rating_count = Column(Integer, nullable=False, default=0)
    blocked = Column(Boolean, nullable=False, default=False)
    block_reason = Column(String(300), nullable=True)
    blocked_by = Column(String, nullable=True)
    blocked_at = Column(DateTime(timezone=True), nullable=True)
    appeal_text = Column(String(1000), nullable=True)
    appeal_at = Column(DateTime(timezone=True), nullable=True)


class LgRating(Base):
    __tablename__ = 'lg_ratings'
    __table_args__ = (UniqueConstraint('booking_id', 'rater_role', name='uq_lg_rating_once'),)

    id = Column(String, primary_key=True, default=_uuid)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=False, index=True)
    rater_role = Column(String(10), nullable=False)            # farmer | driver
    rater_id = Column(String, nullable=False)
    stars = Column(Integer, nullable=False)
    comment = Column(String(500), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now())


class LgDispute(Base):
    __tablename__ = 'lg_disputes'

    id = Column(String, primary_key=True, default=_uuid)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=False, index=True)
    raised_by = Column(String, nullable=False)
    raised_role = Column(String(10), nullable=False)           # farmer | driver | staff
    category = Column(String(20), nullable=False)              # damaged | missing | overcharging | no_show | other
    description = Column(String(2000), nullable=False)
    status = Column(String(12), nullable=False, default='open', index=True)  # open | in_review | resolved
    assigned_to = Column(String, nullable=True)
    outcome = Column(String(30), nullable=True)                # favour_farmer | favour_driver | split | no_fault
    resolution = Column(String(2000), nullable=True)
    resolved_by = Column(String, nullable=True)
    resolved_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class LgNotification(Base):
    """In-app inbox. dedupe_key prevents duplicate sends for the same event."""
    __tablename__ = 'lg_notifications'

    id = Column(String, primary_key=True, default=_uuid)
    user_id = Column(String, ForeignKey('users.id', ondelete='CASCADE'), nullable=False, index=True)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=True, index=True)
    template = Column(String(40), nullable=False)
    language = Column(String(5), nullable=False, default='en')
    title = Column(String(150), nullable=False)
    body = Column(String(600), nullable=False)
    dedupe_key = Column(String(160), nullable=False, unique=True)
    read_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)


class LgStaffTask(Base):
    """Work for staff: 'notify manually' messages (until WhatsApp/SMS are connected), no driver found,
    unconfirmed offline handoffs, SOS, large rate differences, overdue balances, disputes and appeals."""
    __tablename__ = 'lg_staff_tasks'

    id = Column(String, primary_key=True, default=_uuid)
    kind = Column(String(30), nullable=False, index=True)
    booking_id = Column(String, ForeignKey('lg_bookings.id', ondelete='CASCADE'), nullable=True, index=True)
    district = Column(String(80), nullable=True, index=True)
    priority = Column(String(8), nullable=False, default='normal')   # urgent | normal
    title = Column(String(200), nullable=False)
    prefilled_text = Column(String(1000), nullable=True)
    phone_hint = Column(String(20), nullable=True)               # masked, e.g. +91******1234
    dedupe_key = Column(String(160), nullable=False, unique=True)
    status = Column(String(10), nullable=False, default='open', index=True)  # open | done
    done_by = Column(String, nullable=True)
    done_at = Column(DateTime(timezone=True), nullable=True)
    done_note = Column(String(300), nullable=True)
    created_at = Column(DateTime(timezone=True), server_default=func.now(), index=True)
