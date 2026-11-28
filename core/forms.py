from django import forms


class ClientUrlForm(forms.Form):
    url = forms.URLField(
        label="URL del cliente",
        widget=forms.URLInput(
            attrs={
                "class": "neon-input",
                "placeholder": "https://maps.app.goo.gl/e1KVQW9WXdg58e3bA",
            }
        ),
    )
    category = forms.CharField(
        label="Categoría (opcional)",
        required=False,
        widget=forms.TextInput(
            attrs={"class": "neon-input", "placeholder": "Ej. Bar de tapas"}
        ),
    )


class ClientCategoryForm(forms.Form):
    category = forms.CharField(
        label="Categoría",
        widget=forms.TextInput(attrs={"class": "neon-input", "placeholder": "Bar de tapas"}),
    )
