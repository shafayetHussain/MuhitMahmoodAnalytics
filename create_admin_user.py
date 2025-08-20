#!/usr/bin/env python3
"""
Script to create an admin user for the Voter Analytics Dashboard
"""

import asyncio
import os
import bcrypt
from motor.motor_asyncio import AsyncIOMotorClient
from datetime import datetime, timezone
import uuid

# Database configuration
MONGO_URL = "mongodb://localhost:27017"
DB_NAME = "voter_analytics"

def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode('utf-8'), bcrypt.gensalt()).decode('utf-8')

async def create_admin_user():
    # Connect to MongoDB
    client = AsyncIOMotorClient(MONGO_URL)
    db = client[DB_NAME]
    
    # Admin user data
    admin_user = {
        "id": str(uuid.uuid4()),
        "username": "admin",
        "email": "admin@mayormahmood.com",
        "password_hash": hash_password("admin123"),
        "role": "admin",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "is_active": True
    }
    
    # Check if admin user already exists
    existing_user = await db.users.find_one({"username": "admin"})
    if existing_user:
        print("❌ Admin user already exists!")
        return
    
    # Insert admin user
    await db.users.insert_one(admin_user)
    print("✅ Admin user created successfully!")
    print("📧 Username: admin")
    print("🔑 Password: admin123")
    print("⚠️  Please change the password after first login")
    
    # Create manager user as well
    manager_user = {
        "id": str(uuid.uuid4()),
        "username": "manager",
        "email": "manager@mayormahmood.com",
        "password_hash": hash_password("manager123"),
        "role": "manager",
        "created_at": datetime.now(timezone.utc).isoformat(),
        "is_active": True
    }
    
    existing_manager = await db.users.find_one({"username": "manager"})
    if not existing_manager:
        await db.users.insert_one(manager_user)
        print("✅ Manager user created successfully!")
        print("📧 Username: manager")
        print("🔑 Password: manager123")
    
    # Close connection
    client.close()

if __name__ == "__main__":
    asyncio.run(create_admin_user())