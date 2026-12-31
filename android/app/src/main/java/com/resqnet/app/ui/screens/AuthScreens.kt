package com.resqnet.app.ui.screens

import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxSize
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.imePadding
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.systemBarsPadding
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.verticalScroll
import androidx.compose.material.icons.Icons
import androidx.compose.material.icons.outlined.Email
import androidx.compose.material.icons.outlined.Lock
import androidx.compose.material.icons.outlined.Person
import androidx.compose.material.icons.outlined.Phone
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.LaunchedEffect
import androidx.compose.runtime.getValue
import androidx.compose.runtime.mutableIntStateOf
import androidx.compose.runtime.mutableStateOf
import androidx.compose.runtime.remember
import androidx.compose.runtime.setValue
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Brush
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.input.KeyboardType
import androidx.compose.ui.text.style.TextAlign
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.resqnet.app.data.User
import com.resqnet.app.ui.components.ErrorText
import com.resqnet.app.ui.components.FieldLabel
import com.resqnet.app.ui.components.PrimaryButton
import com.resqnet.app.ui.components.QualificationPicker
import com.resqnet.app.ui.components.ResQField
import kotlinx.coroutines.delay
import com.resqnet.app.ui.components.ResQLogo
import com.resqnet.app.ui.components.Wordmark
import com.resqnet.app.ui.theme.Line
import com.resqnet.app.ui.theme.Navy
import com.resqnet.app.ui.theme.Red
import com.resqnet.app.ui.theme.RedBorder
import com.resqnet.app.ui.theme.RedLight
import com.resqnet.app.ui.theme.Slate

@Composable
private fun AuthContainer(content: @Composable () -> Unit) {
    Box(
        modifier = Modifier
            .fillMaxSize()
            .background(Brush.verticalGradient(listOf(RedLight, Color.White, Color.White)))
            .systemBarsPadding()
            .imePadding()
    ) {
        Column(
            modifier = Modifier
                .fillMaxSize()
                .verticalScroll(rememberScrollState())
                .padding(horizontal = 24.dp, vertical = 16.dp),
            horizontalAlignment = Alignment.CenterHorizontally
        ) {
            ResQLogo(size = 92.dp)
            Wordmark(fontSize = 36.sp)
            Text(
                "Offline Emergency Mesh & Responder Network",
                color = Slate,
                fontSize = 14.sp,
                textAlign = TextAlign.Center
            )
            Column(modifier = Modifier.fillMaxWidth()) { content() }
        }
    }
}

@Composable
private fun SwitchAuthLink(prefix: String, action: String, onClick: () -> Unit) {
    Row(
        modifier = Modifier
            .fillMaxWidth()
            .padding(top = 24.dp, bottom = 8.dp),
        horizontalArrangement = Arrangement.Center
    ) {
        Text(prefix, color = Slate, fontSize = 15.sp)
        Text(
            " $action",
            color = Red,
            fontSize = 15.sp,
            fontWeight = FontWeight.Bold,
            modifier = Modifier.clickable { onClick() }
        )
    }
}

@Composable
fun RegisterScreen(
    busy: Boolean = false,
    serverError: String? = null,
    onSendOtp: (User) -> Unit,
    onGoToLogin: () -> Unit
) {
    var name by remember { mutableStateOf("") }
    var email by remember { mutableStateOf("") }
    var phone by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var qualification by remember { mutableStateOf("Doctor") }
    var error by remember { mutableStateOf<String?>(null) }

    AuthContainer {
        FieldLabel("Full Name")
        ResQField(name, { name = it }, "Your full name", icon = Icons.Outlined.Person)

        FieldLabel("Gmail Address")
        ResQField(email, { email = it }, "you@gmail.com", icon = Icons.Outlined.Email, keyboardType = KeyboardType.Email)

        FieldLabel("Mobile Number")
        ResQField(
            phone,
            { phone = it.filter(Char::isDigit).take(10) },
            "98765 43210",
            prefixText = "+91",
            keyboardType = KeyboardType.Phone
        )

        FieldLabel("Password")
        ResQField(password, { password = it }, "Min. 6 characters", icon = Icons.Outlined.Lock, isPassword = true)

        FieldLabel("Medical Qualification")
        QualificationPicker(
            options = listOf("Doctor", "Nurse", "Paramedic", "CPR Volunteer"),
            selected = qualification,
            onSelect = { qualification = it }
        )

        ErrorText(serverError ?: error)
        Spacer(Modifier.height(16.dp))
        PrimaryButton(if (busy) "Connecting to server…" else "Send OTP & Register", enabled = !busy) {
            error = when {
                name.isBlank() -> "Please enter your full name."
                !email.trim().matches(Regex("^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}$")) -> "Enter a valid Gmail address."
                phone.length != 10 -> "Enter a valid 10-digit mobile number."
                password.length < 6 -> "Password must be at least 6 characters."
                else -> null
            }
            if (error == null) {
                onSendOtp(User(name.trim(), email.trim(), phone, password, qualification))
            }
        }
        SwitchAuthLink("Already registered?", "Sign In", onGoToLogin)
    }
}

@Composable
fun LoginScreen(
    busy: Boolean = false,
    serverError: String? = null,
    onLogin: (String, String) -> Unit,
    onGoToRegister: () -> Unit
) {
    var email by remember { mutableStateOf("") }
    var password by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }

    AuthContainer {
        Spacer(Modifier.height(12.dp))
        Text("Welcome back", color = Navy, fontSize = 22.sp, fontWeight = FontWeight.Bold)
        Text("Sign in to stay connected with responders.", color = Slate, fontSize = 14.sp)

        FieldLabel("Gmail Address")
        ResQField(email, { email = it }, "you@gmail.com", icon = Icons.Outlined.Email, keyboardType = KeyboardType.Email)

        FieldLabel("Password")
        ResQField(password, { password = it }, "Your password", icon = Icons.Outlined.Lock, isPassword = true)

        ErrorText(serverError ?: error)
        Spacer(Modifier.height(24.dp))
        PrimaryButton(if (busy) "Signing in…" else "Sign In", enabled = !busy) {
            if (email.isBlank() || password.isBlank()) {
                error = "Enter your email and password."
            } else {
                error = null
                onLogin(email, password)
            }
        }
        SwitchAuthLink("New to ResQNet?", "Register", onGoToRegister)
    }
}

@Composable
fun OtpScreen(
    expectedEmailOtp: String,
    busy: Boolean = false,
    serverError: String? = null,
    onVerified: (String) -> Unit,
    onResend: () -> Unit,
    onBack: () -> Unit
) {
    var emailCode by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }

    AuthContainer {
        Spacer(Modifier.height(12.dp))
        Text("Verify your email", color = Navy, fontSize = 22.sp, fontWeight = FontWeight.Bold)
        Text("Enter the 6-digit code sent to your email.", color = Slate, fontSize = 14.sp)

        if (expectedEmailOtp.isNotBlank()) Text(
            "Demo mode — Email OTP: $expectedEmailOtp",
            color = Red,
            fontWeight = FontWeight.SemiBold,
            fontSize = 14.sp,
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 16.dp)
                .background(RedLight, RoundedCornerShape(12.dp))
                .border(1.dp, RedBorder, RoundedCornerShape(12.dp))
                .padding(12.dp)
        )

        FieldLabel("Email OTP")
        ResQField(
            emailCode,
            { emailCode = it.filter(Char::isDigit).take(6) },
            "••••••",
            icon = Icons.Outlined.Email,
            keyboardType = KeyboardType.NumberPassword
        )

        ErrorText(serverError ?: error)
        Spacer(Modifier.height(24.dp))
        PrimaryButton(if (busy) "Verifying…" else "Verify & Continue", enabled = !busy) {
            if (emailCode.length != 6) error = "Enter the 6-digit code from your email."
            else { error = null; onVerified(emailCode) }
        }
        Row(
            modifier = Modifier
                .fillMaxWidth()
                .padding(top = 24.dp),
            horizontalArrangement = Arrangement.SpaceBetween
        ) {
            Text(
                "Back",
                color = Slate,
                fontWeight = FontWeight.SemiBold,
                modifier = Modifier.clickable { onBack() }
            )
            Text(
                "Resend OTP",
                color = Red,
                fontWeight = FontWeight.Bold,
                modifier = Modifier.clickable(enabled = !busy) {
                    emailCode = ""
                    error = null
                    onResend()
                }
            )
        }
        Box(Modifier.fillMaxWidth().height(1.dp).background(Line))
    }
}

@Composable
fun PhoneVerifyScreen(
    phone: String,
    demoOtp: String?,
    codeSent: Boolean,
    busy: Boolean,
    serverError: String?,
    onSendCode: (String) -> Unit,
    onVerify: (String) -> Unit,
    onSkip: () -> Unit
) {
    var number by remember { mutableStateOf(if (phone.startsWith("+")) phone else if (phone.length == 10) "+91$phone" else "+") }
    var code by remember { mutableStateOf("") }
    var error by remember { mutableStateOf<String?>(null) }
    var resendSeconds by remember { mutableIntStateOf(0) }
    LaunchedEffect(codeSent) { if (codeSent) resendSeconds = 60 }
    LaunchedEffect(resendSeconds) {
        if (resendSeconds > 0) {
            delay(1000)
            resendSeconds -= 1
        }
    }

    AuthContainer {
        Spacer(Modifier.height(12.dp))
        Text("Verify your phone", color = Navy, fontSize = 22.sp, fontWeight = FontWeight.Bold)
        Text(
            "Nearby responders only get your emergency SMS if your number is verified.",
            color = Slate, fontSize = 14.sp
        )

        FieldLabel("Mobile number with country code")
        ResQField(
            number,
            { number = it.filter { ch -> ch.isDigit() || ch == '+' }.take(16) },
            "+919876543210",
            icon = Icons.Outlined.Phone,
            keyboardType = KeyboardType.Phone
        )

        if (!codeSent) {
            ErrorText(serverError ?: error)
            Spacer(Modifier.height(20.dp))
            PrimaryButton(if (busy) "Sending code…" else "Send verification code", enabled = !busy) {
                if (!number.matches(Regex("^\\+[1-9]\\d{7,14}$"))) {
                    error = "Enter your number with country code, e.g. +919876543210."
                } else {
                    error = null
                    onSendCode(number)
                }
            }
        } else {
            demoOtp?.let {
                Text(
                    "Demo mode — your email OTP is $it",
                    color = Red, fontWeight = FontWeight.SemiBold, fontSize = 14.sp,
                    modifier = Modifier.fillMaxWidth().padding(top = 16.dp)
                        .background(RedLight, RoundedCornerShape(12.dp))
                        .border(1.dp, RedBorder, RoundedCornerShape(12.dp)).padding(12.dp)
                )
            }
            FieldLabel("6-digit code from email")
            ResQField(
                code,
                { code = it.filter(Char::isDigit).take(6) },
                "• • • • • •",
                icon = Icons.Outlined.Lock,
                keyboardType = KeyboardType.NumberPassword
            )
            ErrorText(serverError ?: error)
            Spacer(Modifier.height(20.dp))
            PrimaryButton(if (busy) "Verifying…" else "Verify & Continue", enabled = !busy) {
                if (code.length != 6) error = "Enter the 6-digit code."
                else { error = null; onVerify(code) }
            }
            val canResend = !busy && resendSeconds == 0
            Text(
                if (resendSeconds > 0) "Resend in ${resendSeconds}s" else "Resend code",
                color = if (canResend) Red else Slate, fontWeight = FontWeight.Bold,
                modifier = Modifier.padding(top = 20.dp).clickable(enabled = canResend) {
                    code = ""
                    resendSeconds = 60
                    onSendCode(number)
                }
            )
        }

        Text(
            "Skip for now",
            color = Slate, fontWeight = FontWeight.SemiBold,
            modifier = Modifier.padding(top = 28.dp).clickable(enabled = !busy) { onSkip() }
        )
        Box(Modifier.fillMaxWidth().height(1.dp).background(Line))
    }
}
