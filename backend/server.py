from fastapi import FastAPI, APIRouter, HTTPException, Depends, UploadFile, File, status
from fastapi.security import HTTPBearer, HTTPAuthorizationCredentials
from dotenv import load_dotenv
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
import os
import logging
from pathlib import Path
from pydantic import BaseModel, Field
from typing import List, Optional, Dict, Any
import uuid
from datetime import datetime, timezone, timedelta
import jwt
import bcrypt
import pandas as pd
import io
from enum import Enum

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / '.env')

# MongoDB connection
mongo_url = os.environ['MONGO_URL']
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ['DB_NAME']]

# Create the main app without a prefix
app = FastAPI(title="Voter Analytics Dashboard", version="1.0.0")

# Create a router with the /api prefix
api_router = APIRouter(prefix="/api")

# JWT Configuration
JWT_SECRET = os.environ.get('JWT_SECRET', 'your-secret-key-change-in-production')
JWT_ALGORITHM = 'HS256'
security = HTTPBearer()

# Enums
class UserRole(str, Enum):
    ADMIN = "admin"
    MANAGER = "manager"
    VOLUNTEER = "volunteer"

class VoterStatus(str, Enum):
    REGISTERED = "registered"
    ABSENTEE = "absentee"
    EARLY_VOTED = "early_voted"
    NOT_VOTED = "not_voted"

class OutreachStatus(str, Enum):
    NOT_CONTACTED = "not_contacted"
    CONTACTED = "contacted"
    COMMITTED = "committed"
    REFUSED = "refused"

# Database Models
class User(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    username: str
    email: str
    role: UserRole
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    is_active: bool = True

class UserCreate(BaseModel):
    username: str
    email: str
    password: str
    role: UserRole = UserRole.VOLUNTEER

class UserLogin(BaseModel):
    username: str
    password: str

class Voter(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    voter_id: str
    first_name: str
    last_name: str
    address: str
    street: str
    city: str
    zip_code: str
    phone: Optional[str] = None
    email_address: Optional[str] = None
    voter_status: VoterStatus
    outreach_status: OutreachStatus = OutreachStatus.NOT_CONTACTED
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class OutreachActivity(BaseModel):
    id: str = Field(default_factory=lambda: str(uuid.uuid4()))
    voter_id: str
    volunteer_id: str
    contact_date: datetime
    contact_method: str  # phone, door, email
    outcome: OutreachStatus
    notes: Optional[str] = None
    created_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))

class StreetAnalytics(BaseModel):
    street: str
    total_voters: int
    absentee_voters: int
    contacted_voters: int
    committed_voters: int

# Utility Functions
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

def verify_password(password: str, hashed: str) -> bool:
    return bcrypt.checkpw(password.encode('utf-8'), hashed.encode('utf-8'))

def create_access_token(data: dict):
    to_encode = data.copy()
    expire = datetime.now(timezone.utc) + timedelta(hours=24)
    to_encode.update({"exp": expire})
    encoded_jwt = jwt.encode(to_encode, JWT_SECRET, algorithm=JWT_ALGORITHM)
    return encoded_jwt

async def get_current_user(credentials: HTTPAuthorizationCredentials = Depends(security)):
    try:
        payload = jwt.decode(credentials.credentials, JWT_SECRET, algorithms=[JWT_ALGORITHM])
        username: str = payload.get("sub")
        if username is None:
            raise HTTPException(status_code=401, detail="Invalid authentication credentials")
        user = await db.users.find_one({"username": username})
        if user is None:
            raise HTTPException(status_code=401, detail="User not found")
        return User(**user)
    except jwt.PyJWTError:
        raise HTTPException(status_code=401, detail="Invalid authentication credentials")

def require_role(required_roles: List[UserRole]):
    def role_checker(current_user: User = Depends(get_current_user)):
        if current_user.role not in required_roles:
            raise HTTPException(status_code=403, detail="Insufficient permissions")
        return current_user
    return role_checker

def prepare_for_mongo(data):
    """Convert datetime objects to ISO strings for MongoDB storage"""
    if isinstance(data, dict):
        for key, value in data.items():
            if isinstance(value, datetime):
                data[key] = value.isoformat()
    return data

def parse_from_mongo(item):
    """Parse datetime strings back from MongoDB"""
    if isinstance(item, dict):
        for key, value in item.items():
            if isinstance(value, str) and key.endswith('_at'):
                try:
                    item[key] = datetime.fromisoformat(value)
                except:
                    pass
    return item

# Authentication Routes
@api_router.post("/auth/register")
async def register_user(user_data: UserCreate):
    # Check if user already exists
    existing_user = await db.users.find_one({"username": user_data.username})
    if existing_user:
        raise HTTPException(status_code=400, detail="Username already exists")
    
    # Hash password and create user
    hashed_password = hash_password(user_data.password)
    user_dict = user_data.dict()
    del user_dict['password']
    user_dict['password_hash'] = hashed_password
    
    user = User(**user_dict)
    user_dict = prepare_for_mongo(user.dict())
    await db.users.insert_one(user_dict)
    return {"message": "User created successfully", "user_id": user.id}

@api_router.post("/auth/login")
async def login_user(login_data: UserLogin):
    user = await db.users.find_one({"username": login_data.username})
    if not user or not verify_password(login_data.password, user['password_hash']):
        raise HTTPException(status_code=401, detail="Invalid credentials")
    
    if not user.get('is_active', True):
        raise HTTPException(status_code=401, detail="Account is deactivated")
    
    access_token = create_access_token(data={"sub": user['username']})
    return {"access_token": access_token, "token_type": "bearer", "user": User(**user)}

@api_router.get("/auth/me", response_model=User)
async def get_current_user_info(current_user: User = Depends(get_current_user)):
    return current_user

# Voter Management Routes
@api_router.post("/voters/upload")
async def upload_voter_data(
    file: UploadFile = File(...),
    current_user: User = Depends(require_role([UserRole.ADMIN, UserRole.MANAGER]))
):
    if not file.filename.endswith(('.xlsx', '.xls', '.csv')):
        raise HTTPException(status_code=400, detail="Only Excel and CSV files are supported")
    
    try:
        # Read file content
        content = await file.read()
        
        if file.filename.endswith('.csv'):
            df = pd.read_csv(io.StringIO(content.decode('utf-8')))
        else:
            df = pd.read_excel(io.BytesIO(content))
        
        # Expected columns mapping (flexible column names)
        column_mapping = {
            'voter_id': ['voter_id', 'id', 'voter id', 'registration_id'],
            'first_name': ['first_name', 'first name', 'fname', 'firstname'],
            'last_name': ['last_name', 'last name', 'lname', 'lastname'],
            'address': ['address', 'street_address', 'home_address'],
            'street': ['street', 'street_name', 'road'],
            'city': ['city', 'town'],
            'zip_code': ['zip_code', 'zip', 'postal_code', 'zipcode'],
            'phone': ['phone', 'phone_number', 'telephone'],
            'email_address': ['email', 'email_address', 'email_addr'],
            'voter_status': ['voter_status', 'status', 'voting_status']
        }
        
        # Normalize column names
        df.columns = df.columns.str.lower().str.strip()
        
        # Map columns
        mapped_columns = {}
        for standard_col, possible_names in column_mapping.items():
            for possible_name in possible_names:
                if possible_name in df.columns:
                    mapped_columns[standard_col] = possible_name
                    break
        
        voters_data = []
        for _, row in df.iterrows():
            try:
                # Extract street from address if not provided
                street = row.get(mapped_columns.get('street', ''), '')
                if not street and 'address' in mapped_columns:
                    address = str(row[mapped_columns['address']])
                    # Simple street extraction (first part before comma or number)
                    street = address.split(',')[0].strip() if ',' in address else address.split()[0] if address.split() else ''
                
                voter_status = str(row.get(mapped_columns.get('voter_status', ''), 'registered')).lower()
                if 'absentee' in voter_status:
                    voter_status = VoterStatus.ABSENTEE
                elif 'early' in voter_status:
                    voter_status = VoterStatus.EARLY_VOTED
                elif 'not_voted' in voter_status or 'not voted' in voter_status:
                    voter_status = VoterStatus.NOT_VOTED
                else:
                    voter_status = VoterStatus.REGISTERED
                
                voter = Voter(
                    voter_id=str(row[mapped_columns['voter_id']]),
                    first_name=str(row[mapped_columns['first_name']]),
                    last_name=str(row[mapped_columns['last_name']]),
                    address=str(row[mapped_columns['address']]),
                    street=street,
                    city=str(row.get(mapped_columns.get('city', ''), '')),
                    zip_code=str(row.get(mapped_columns.get('zip_code', ''), '')),
                    phone=str(row.get(mapped_columns.get('phone', ''), '')),
                    email_address=str(row.get(mapped_columns.get('email_address', ''), '')),
                    voter_status=voter_status
                )
                voters_data.append(prepare_for_mongo(voter.dict()))
            except Exception as e:
                continue  # Skip invalid rows
        
        # Insert voters data
        if voters_data:
            await db.voters.insert_many(voters_data)
        
        return {
            "message": f"Successfully uploaded {len(voters_data)} voters",
            "total_rows": len(df),
            "processed_rows": len(voters_data)
        }
    
    except Exception as e:
        raise HTTPException(status_code=400, detail=f"Error processing file: {str(e)}")

@api_router.get("/voters", response_model=List[Voter])
async def get_voters(
    street: Optional[str] = None,
    voter_status: Optional[VoterStatus] = None,
    outreach_status: Optional[OutreachStatus] = None,
    current_user: User = Depends(get_current_user)
):
    query = {}
    if street:
        query['street'] = {"$regex": street, "$options": "i"}
    if voter_status:
        query['voter_status'] = voter_status
    if outreach_status:
        query['outreach_status'] = outreach_status
    
    voters = await db.voters.find(query).to_list(1000)
    return [Voter(**parse_from_mongo(voter)) for voter in voters]

@api_router.get("/analytics/streets", response_model=List[StreetAnalytics])
async def get_street_analytics(current_user: User = Depends(get_current_user)):
    pipeline = [
        {
            "$group": {
                "_id": "$street",
                "total_voters": {"$sum": 1},
                "absentee_voters": {
                    "$sum": {"$cond": [{"$eq": ["$voter_status", "absentee"]}, 1, 0]}
                },
                "contacted_voters": {
                    "$sum": {"$cond": [{"$ne": ["$outreach_status", "not_contacted"]}, 1, 0]}
                },
                "committed_voters": {
                    "$sum": {"$cond": [{"$eq": ["$outreach_status", "committed"]}, 1, 0]}
                }
            }
        },
        {"$match": {"_id": {"$ne": ""}}},
        {"$sort": {"total_voters": -1}}
    ]
    
    results = await db.voters.aggregate(pipeline).to_list(None)
    
    return [
        StreetAnalytics(
            street=result["_id"],
            total_voters=result["total_voters"],
            absentee_voters=result["absentee_voters"],
            contacted_voters=result["contacted_voters"],
            committed_voters=result["committed_voters"]
        )
        for result in results
    ]

@api_router.get("/analytics/summary")
async def get_analytics_summary(current_user: User = Depends(get_current_user)):
    total_voters = await db.voters.count_documents({})
    absentee_voters = await db.voters.count_documents({"voter_status": "absentee"})
    contacted_voters = await db.voters.count_documents({"outreach_status": {"$ne": "not_contacted"}})
    committed_voters = await db.voters.count_documents({"outreach_status": "committed"})
    
    return {
        "total_voters": total_voters,
        "absentee_voters": absentee_voters,
        "contacted_voters": contacted_voters,
        "committed_voters": committed_voters,
        "contact_rate": round((contacted_voters / total_voters * 100) if total_voters > 0 else 0, 2),
        "commitment_rate": round((committed_voters / total_voters * 100) if total_voters > 0 else 0, 2)
    }

# Outreach Management
@api_router.post("/outreach", response_model=OutreachActivity)
async def create_outreach_activity(
    activity: OutreachActivity,
    current_user: User = Depends(get_current_user)
):
    activity.volunteer_id = current_user.id
    activity_dict = prepare_for_mongo(activity.dict())
    await db.outreach_activities.insert_one(activity_dict)
    
    # Update voter outreach status
    await db.voters.update_one(
        {"id": activity.voter_id},
        {"$set": {"outreach_status": activity.outcome, "updated_at": datetime.now(timezone.utc).isoformat()}}
    )
    
    return activity

# Include the router in the main app
app.include_router(api_router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get('CORS_ORIGINS', '*').split(','),
    allow_methods=["*"],
    allow_headers=["*"],
)

# Configure logging
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

@app.on_event("shutdown")
async def shutdown_db_client():
    client.close()