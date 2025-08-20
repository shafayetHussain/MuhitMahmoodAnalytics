import requests
import sys
import json
from datetime import datetime

class VoterAnalyticsAPITester:
    def __init__(self, base_url="https://electoral-insights.preview.emergentagent.com"):
        self.base_url = base_url
        self.api_url = f"{base_url}/api"
        self.admin_token = None
        self.manager_token = None
        self.tests_run = 0
        self.tests_passed = 0

    def run_test(self, name, method, endpoint, expected_status, data=None, token=None, files=None):
        """Run a single API test"""
        url = f"{self.api_url}/{endpoint}"
        headers = {'Content-Type': 'application/json'}
        if token:
            headers['Authorization'] = f'Bearer {token}'
        
        # For file uploads, remove Content-Type header to let requests set it
        if files:
            del headers['Content-Type']

        self.tests_run += 1
        print(f"\n🔍 Testing {name}...")
        print(f"   URL: {url}")
        
        try:
            if method == 'GET':
                response = requests.get(url, headers=headers)
            elif method == 'POST':
                if files:
                    response = requests.post(url, files=files, headers=headers)
                else:
                    response = requests.post(url, json=data, headers=headers)

            success = response.status_code == expected_status
            if success:
                self.tests_passed += 1
                print(f"✅ Passed - Status: {response.status_code}")
                try:
                    response_data = response.json()
                    if isinstance(response_data, dict) and len(str(response_data)) < 500:
                        print(f"   Response: {response_data}")
                    elif isinstance(response_data, list):
                        print(f"   Response: List with {len(response_data)} items")
                except:
                    print(f"   Response: {response.text[:200]}...")
            else:
                print(f"❌ Failed - Expected {expected_status}, got {response.status_code}")
                print(f"   Error: {response.text}")

            return success, response.json() if response.headers.get('content-type', '').startswith('application/json') else response.text

        except Exception as e:
            print(f"❌ Failed - Error: {str(e)}")
            return False, {}

    def test_admin_login(self):
        """Test admin login and get token"""
        print("\n" + "="*50)
        print("TESTING ADMIN AUTHENTICATION")
        print("="*50)
        
        success, response = self.run_test(
            "Admin Login",
            "POST",
            "auth/login",
            200,
            data={"username": "admin", "password": "admin123"}
        )
        if success and isinstance(response, dict) and 'access_token' in response:
            self.admin_token = response['access_token']
            print(f"✅ Admin token obtained successfully")
            return True
        print(f"❌ Admin login failed")
        return False

    def test_manager_login(self):
        """Test manager login and get token"""
        success, response = self.run_test(
            "Manager Login",
            "POST",
            "auth/login",
            200,
            data={"username": "manager", "password": "manager123"}
        )
        if success and isinstance(response, dict) and 'access_token' in response:
            self.manager_token = response['access_token']
            print(f"✅ Manager token obtained successfully")
            return True
        print(f"❌ Manager login failed")
        return False

    def test_invalid_login(self):
        """Test login with invalid credentials"""
        success, response = self.run_test(
            "Invalid Login",
            "POST",
            "auth/login",
            401,
            data={"username": "invalid", "password": "invalid"}
        )
        return success

    def test_auth_me_endpoint(self):
        """Test /auth/me endpoint with admin token"""
        print("\n" + "="*50)
        print("TESTING USER INFO ENDPOINTS")
        print("="*50)
        
        if not self.admin_token:
            print("❌ No admin token available for /auth/me test")
            return False
            
        success, response = self.run_test(
            "Get Current User Info (Admin)",
            "GET",
            "auth/me",
            200,
            token=self.admin_token
        )
        return success

    def test_auth_me_without_token(self):
        """Test /auth/me endpoint without token"""
        success, response = self.run_test(
            "Get Current User Info (No Token)",
            "GET",
            "auth/me",
            401
        )
        return success

    def test_analytics_endpoints(self):
        """Test analytics endpoints"""
        print("\n" + "="*50)
        print("TESTING ANALYTICS ENDPOINTS")
        print("="*50)
        
        if not self.admin_token:
            print("❌ No admin token available for analytics tests")
            return False

        # Test summary endpoint
        success1, response1 = self.run_test(
            "Analytics Summary",
            "GET",
            "analytics/summary",
            200,
            token=self.admin_token
        )

        # Test streets endpoint
        success2, response2 = self.run_test(
            "Street Analytics",
            "GET",
            "analytics/streets",
            200,
            token=self.admin_token
        )

        return success1 and success2

    def test_voters_endpoint(self):
        """Test voters endpoint"""
        print("\n" + "="*50)
        print("TESTING VOTERS ENDPOINTS")
        print("="*50)
        
        if not self.admin_token:
            print("❌ No admin token available for voters tests")
            return False

        success, response = self.run_test(
            "Get Voters List",
            "GET",
            "voters",
            200,
            token=self.admin_token
        )
        return success

    def test_voters_without_auth(self):
        """Test voters endpoint without authentication"""
        success, response = self.run_test(
            "Get Voters List (No Auth)",
            "GET",
            "voters",
            401
        )
        return success

    def test_upload_endpoint_access(self):
        """Test upload endpoint access control"""
        print("\n" + "="*50)
        print("TESTING UPLOAD ENDPOINT ACCESS")
        print("="*50)
        
        # Test without authentication
        success1, response1 = self.run_test(
            "Upload Without Auth",
            "POST",
            "voters/upload",
            401
        )

        # Test with admin token (should work but fail due to no file)
        if self.admin_token:
            success2, response2 = self.run_test(
                "Upload With Admin Token (No File)",
                "POST",
                "voters/upload",
                422,  # Unprocessable Entity due to missing file
                token=self.admin_token
            )
        else:
            success2 = False
            print("❌ No admin token available for upload test")

        return success1 and success2

    def test_health_check(self):
        """Test if the backend is responding"""
        print("\n" + "="*50)
        print("TESTING BACKEND HEALTH")
        print("="*50)
        
        try:
            response = requests.get(f"{self.base_url}/docs", timeout=10)
            if response.status_code == 200:
                print("✅ Backend is responding - FastAPI docs accessible")
                return True
            else:
                print(f"❌ Backend health check failed - Status: {response.status_code}")
                return False
        except Exception as e:
            print(f"❌ Backend health check failed - Error: {str(e)}")
            return False

def main():
    print("🚀 Starting Voter Analytics Dashboard API Tests")
    print("=" * 60)
    
    tester = VoterAnalyticsAPITester()
    
    # Test backend health first
    if not tester.test_health_check():
        print("\n❌ Backend is not responding. Stopping tests.")
        return 1

    # Test authentication
    admin_login_success = tester.test_admin_login()
    manager_login_success = tester.test_manager_login()
    
    # Test invalid login
    tester.test_invalid_login()
    
    # Test auth/me endpoints
    tester.test_auth_me_endpoint()
    tester.test_auth_me_without_token()
    
    # Test analytics endpoints (requires authentication)
    tester.test_analytics_endpoints()
    
    # Test voters endpoints
    tester.test_voters_endpoint()
    tester.test_voters_without_auth()
    
    # Test upload endpoint access control
    tester.test_upload_endpoint_access()

    # Print final results
    print("\n" + "="*60)
    print("📊 FINAL TEST RESULTS")
    print("="*60)
    print(f"Tests Run: {tester.tests_run}")
    print(f"Tests Passed: {tester.tests_passed}")
    print(f"Tests Failed: {tester.tests_run - tester.tests_passed}")
    print(f"Success Rate: {(tester.tests_passed / tester.tests_run * 100):.1f}%")
    
    if tester.tests_passed == tester.tests_run:
        print("\n🎉 All tests passed! Backend API is working correctly.")
        return 0
    else:
        print(f"\n⚠️  {tester.tests_run - tester.tests_passed} test(s) failed. Check the issues above.")
        return 1

if __name__ == "__main__":
    sys.exit(main())