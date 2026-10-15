// firebase.js
import { initializeApp } from "firebase/app";
import { getAuth, signInWithEmailAndPassword } from "firebase/auth";
import { getFirestore } from "firebase/firestore";

// CrowdTrust snapshot: configuration values removed; the popup does not use this file.
const firebaseConfig = {
  apiKey: "<FIREBASE_API_KEY>",
  authDomain: "<FIREBASE_AUTH_DOMAIN>",
  databaseURL: "<FIREBASE_DATABASE_URL>",
  projectId: "<FIREBASE_PROJECT_ID>",
  storageBucket: "<FIREBASE_STORAGE_BUCKET>",
  messagingSenderId: "<FIREBASE_MESSAGING_SENDER_ID>",
  appId: "<FIREBASE_APP_ID>",
  measurementId: "<FIREBASE_MEASUREMENT_ID>"
};

// Initialize Firebase
const app = initializeApp(firebaseConfig);
export const auth = getAuth(app);
export const db = getFirestore(app);